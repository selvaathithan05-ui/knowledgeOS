from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
import uuid

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException, Response
import jwt
import pytest
from starlette.requests import Request

from app.api.deps import get_current_user
from app.api.v1.endpoints.auth import get_me, login, logout, signup
from app.core.config import settings
from app.database.models.document import Document
from app.database.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services.auth.auth_service import AuthService
from app.services.auth.security import TokenError
from app.services.auth.supabase_auth import SupabaseAuthClient, decode_supabase_jwt
from app.services.document_service import DocumentService
from app.services.storage_service import StorageService


def _make_es256_keypair():
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()
    return private_key, public_key


def _sign_supabase_jwt(
    private_key,
    sub: uuid.UUID,
    email: str = "ada@example.com",
    exp_delta: timedelta = timedelta(minutes=30),
    aud: str = "authenticated",
    issuer: str | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    iss = issuer or f"{(settings.SUPABASE_URL or 'https://example.supabase.co').rstrip('/')}/auth/v1"
    payload = {
        "sub": str(sub),
        "email": email,
        "aud": aud,
        "iss": iss,
        "iat": now,
        "exp": now + exp_delta,
        "user_metadata": {"full_name": "Ada Lovelace"},
    }
    return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": "test-kid"})


def _fake_request(headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    return Request({"type": "http", "method": "GET", "path": "/api/v1/auth/me", "headers": headers or []})


def test_supabase_signup_and_duplicate_rejection():
    supa_uid = uuid.uuid4()
    mock_resp_ok = MagicMock()
    mock_resp_ok.status_code = 200
    mock_resp_ok.content = b"{}"
    mock_resp_ok.json.return_value = {
        "access_token": "tok-123",
        "expires_in": 3600,
        "user": {
            "id": str(supa_uid),
            "email": "ada@example.com",
            "user_metadata": {"full_name": "Ada Lovelace"},
            "identities": [{"id": "id-1"}],
        },
    }

    mock_db = MagicMock()
    mock_db.get.return_value = None
    mock_db.scalar.return_value = None

    with patch("app.services.auth.supabase_auth.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.post.return_value = mock_resp_ok
        client = SupabaseAuthClient(supabase_url="https://demo.supabase.co", anon_key="anon")
        res = signup(
            payload=RegisterRequest(full_name="Ada Lovelace", email="Ada@Example.com", password="Password1"),
            response=Response(),
            db=mock_db,
            service=AuthService(),
            supabase_client=client,
        )
        assert res.user.id == supa_uid
        assert res.user.email == "ada@example.com"
        assert res.email_confirmation_required is False
        added_user = mock_db.add.call_args.args[0]
        assert added_user.hashed_password is None

    # Duplicate registration (obfuscated empty identities or 409)
    mock_resp_dup = MagicMock()
    mock_resp_dup.status_code = 200
    mock_resp_dup.content = b"{}"
    mock_resp_dup.json.return_value = {
        "user": {"id": str(supa_uid), "email": "ada@example.com", "identities": []}
    }
    with patch("app.services.auth.supabase_auth.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.post.return_value = mock_resp_dup
        client = SupabaseAuthClient(supabase_url="https://demo.supabase.co", anon_key="anon")
        with pytest.raises(HTTPException) as exc_info:
            AuthService().signup_supabase(
                mock_db,
                RegisterRequest(full_name="Ada", email="ada@example.com", password="Password1"),
                client,
            )
        assert exc_info.value.status_code == 409


def test_supabase_login_success_and_invalid_credentials():
    supa_uid = uuid.uuid4()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.content = b"{}"
    mock_resp.json.return_value = {
        "access_token": "jwt-token-xyz",
        "expires_in": 3600,
        "user": {
            "id": str(supa_uid),
            "email": "ada@example.com",
            "user_metadata": {"full_name": "Ada Lovelace"},
        },
    }
    mock_db = MagicMock()
    mock_db.get.return_value = None
    mock_db.scalar.return_value = None

    with patch("app.services.auth.supabase_auth.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.post.return_value = mock_resp
        client = SupabaseAuthClient(supabase_url="https://demo.supabase.co", anon_key="anon")
        resp_obj = Response()
        res = login(
            payload=LoginRequest(email="ada@example.com", password="Password1"),
            response=resp_obj,
            db=mock_db,
            service=AuthService(),
            supabase_client=client,
        )
        assert res.user.id == supa_uid
        assert settings.AUTH_COOKIE_NAME in (resp_obj.headers.get("set-cookie") or "")

    # Invalid credentials -> 401
    mock_bad = MagicMock()
    mock_bad.status_code = 400
    mock_bad.content = b"{}"
    mock_bad.json.return_value = {"error_description": "Invalid login credentials"}
    with patch("app.services.auth.supabase_auth.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.post.return_value = mock_bad
        client = SupabaseAuthClient(supabase_url="https://demo.supabase.co", anon_key="anon")
        with pytest.raises(HTTPException) as exc_info:
            AuthService().login_supabase(
                mock_db,
                LoginRequest(email="ada@example.com", password="WrongPassword1"),
                client,
            )
        assert exc_info.value.status_code == 401


def test_supabase_jwt_verification_expiration_logout_and_me(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://demo.supabase.co")

    priv, pub = _make_es256_keypair()
    other_priv, _ = _make_es256_keypair()
    uid = uuid.uuid4()

    valid_tok = _sign_supabase_jwt(priv, uid, issuer="https://demo.supabase.co/auth/v1")
    wrong_sig_tok = _sign_supabase_jwt(other_priv, uid, issuer="https://demo.supabase.co/auth/v1")
    expired_tok = _sign_supabase_jwt(
        priv, uid, exp_delta=timedelta(minutes=-5), issuer="https://demo.supabase.co/auth/v1"
    )
    wrong_aud_tok = _sign_supabase_jwt(
        priv, uid, aud="wrong-aud", issuer="https://demo.supabase.co/auth/v1"
    )

    mock_jwk_client = MagicMock()
    mock_jwk_client.get_signing_key_from_jwt.return_value = MagicMock(key=pub)

    mock_db = MagicMock()
    mock_db.get.return_value = None
    mock_db.scalar.return_value = None

    with patch("app.services.auth.supabase_auth._get_jwk_client", return_value=mock_jwk_client):
        # Unauthenticated -> 401
        with pytest.raises(HTTPException) as no_auth:
            get_current_user(_fake_request(), db=mock_db)
        assert no_auth.value.status_code == 401

        # Valid JWT lazily syncs public.users and returns /auth/me profile
        user = get_current_user(
            _fake_request([(b"authorization", f"Bearer {valid_tok}".encode())]),
            db=mock_db,
        )
        assert user.id == uid
        assert user.hashed_password is None
        me = get_me(current_user=user)
        assert me.id == uid
        assert me.email == "ada@example.com"

        # Invalid signature -> 401
        with pytest.raises(HTTPException) as bad_sig:
            get_current_user(
                _fake_request([(b"authorization", f"Bearer {wrong_sig_tok}".encode())]),
                db=mock_db,
            )
        assert bad_sig.value.status_code == 401

        # Wrong audience -> 401
        with pytest.raises(HTTPException) as bad_aud:
            get_current_user(
                _fake_request([(b"authorization", f"Bearer {wrong_aud_tok}".encode())]),
                db=mock_db,
            )
        assert bad_aud.value.status_code == 401

        # Expired -> 401
        with pytest.raises(HTTPException) as exp_err:
            get_current_user(
                _fake_request([(b"authorization", f"Bearer {expired_tok}".encode())]),
                db=mock_db,
            )
        assert exp_err.value.status_code == 401

        # Logout revokes token immediately
        logout_res = logout(
            request=_fake_request([(b"authorization", f"Bearer {valid_tok}".encode())]),
            response=Response(),
            supabase_client=SupabaseAuthClient(supabase_url="https://demo.supabase.co", anon_key=""),
        )
        assert logout_res.logged_out is True
        with pytest.raises(TokenError, match="revoked"):
            decode_supabase_jwt(valid_tok)


def test_supabase_user_ownership_isolation(tmp_path):
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    doc_id = uuid.uuid4()

    doc = Document(
        id=doc_id,
        owner_id=user_a,
        title="private.pdf",
        original_filename="private.pdf",
        stored_filename=f"{doc_id}_private.pdf",
        file_type="pdf",
        file_size=100,
        source_type="file",
        status="completed",
    )
    mock_db = MagicMock()
    mock_db.get.return_value = doc

    svc = DocumentService(storage=StorageService(base_dir=str(tmp_path / "storage")))
    assert svc.get_document(mock_db, doc_id, owner_id=user_a).id == doc_id

    with pytest.raises(HTTPException) as exc:
        svc.get_document(mock_db, doc_id, owner_id=user_b)
    assert exc.value.status_code == 403
