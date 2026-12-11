import type {
  AskRequest,
  AskResponse,
  AuthResponse,
  ChangePasswordPayload,
  ConversationCreatePayload,
  ConversationDeleteResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationMessagePayload,
  ConversationResponse,
  ConversationUpdatePayload,
  DatabaseHealthResponse,
  DocumentDeleteResponse,
  DocumentItem,
  DocumentListResponse,
  DocumentUploadResponse,
  HealthResponse,
  LoginPayload,
  LogoutResponse,
  MessageListResponse,
  RegisterPayload,
  SearchRequest,
  SearchResponse,
  UserProfile,
} from "@/types/api";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

const API_V1 = `${API_BASE_URL}/api/v1`;

export class ApiError extends Error {
  status: number;

  constructor(message: string, status = 500) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let onUnauthorizedHandler: (() => void) | null = null;

export function setOnUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

function extractErrorMessage(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const record = data as Record<string, unknown>;
  if (Array.isArray(record.details) && record.details.length > 0) {
    const first = record.details[0] as Record<string, unknown> | undefined;
    if (typeof first?.msg === "string" && first.msg.trim()) {
      return first.msg;
    }
  }
  if (typeof record.message === "string" && record.message.trim()) {
    return record.message;
  }
  if (typeof record.detail === "string" && record.detail.trim()) {
    return record.detail;
  }
  if (Array.isArray(record.detail) && record.detail.length > 0) {
    const first = record.detail[0] as Record<string, unknown> | undefined;
    if (typeof first?.msg === "string" && first.msg.trim()) {
      return first.msg;
    }
  }
  return fallback;
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  notifyUnauthorized = true
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_V1}${path}`, {
      ...init,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new ApiError(
      "Unable to reach KnowledgeOS backend. Ensure the FastAPI server is running.",
      0
    );
  }

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const data: unknown = await response.json();
      detail = extractErrorMessage(data, detail);
    } catch {
      // keep generic status message
    }
    if (response.status === 401 && notifyUnauthorized && onUnauthorizedHandler) {
      onUnauthorizedHandler();
    }
    throw new ApiError(detail, response.status);
  }

  return (await response.json()) as T;
}

export function signupUser(payload: RegisterPayload): Promise<AuthResponse> {
  return requestJson<AuthResponse>(
    "/auth/signup",
    { method: "POST", body: JSON.stringify(payload) },
    false
  );
}

export const registerUser = signupUser;

export function loginUser(payload: LoginPayload): Promise<AuthResponse> {
  return requestJson<AuthResponse>(
    "/auth/login",
    { method: "POST", body: JSON.stringify(payload) },
    false
  );
}

export function logoutUser(): Promise<LogoutResponse> {
  return requestJson<LogoutResponse>("/auth/logout", { method: "POST" }, false);
}

export function getMe(): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/me", undefined, false);
}

export function changePassword(
  payload: ChangePasswordPayload
): Promise<LogoutResponse> {
  return requestJson<LogoutResponse>("/auth/change-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
}

export function getDatabaseHealth(): Promise<DatabaseHealthResponse> {
  return requestJson<DatabaseHealthResponse>("/health/databases");
}

export function listDocuments(): Promise<DocumentListResponse> {
  return requestJson<DocumentListResponse>("/documents");
}

export function getDocument(
  documentId: string,
  signal?: AbortSignal
): Promise<DocumentItem> {
  return requestJson<DocumentItem>(
    `/documents/${encodeURIComponent(documentId)}`,
    signal ? { signal } : undefined
  );
}

export function deleteDocument(documentId: string): Promise<DocumentDeleteResponse> {
  return requestJson<DocumentDeleteResponse>(
    `/documents/${encodeURIComponent(documentId)}`,
    { method: "DELETE" }
  );
}

export function embedDocument(
  documentId: string,
  force = false
): Promise<DocumentItem> {
  const query = force ? "?force=true" : "";
  return requestJson<DocumentItem>(
    `/documents/${encodeURIComponent(documentId)}/embed${query}`,
    { method: "POST" }
  );
}

export function searchDocuments(payload: SearchRequest): Promise<SearchResponse> {
  return requestJson<SearchResponse>("/search", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

function buildQueryString(
  params: Record<string, string | number | null | undefined>
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export function askAssistant(payload: AskRequest): Promise<AskResponse> {
  return requestJson<AskResponse>("/ask", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function createConversation(
  payload: ConversationCreatePayload = {}
): Promise<ConversationResponse> {
  return requestJson<ConversationResponse>("/conversations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listConversations(params?: {
  workspaceId?: string | null;
  limit?: number;
  offset?: number;
}): Promise<ConversationListResponse> {
  const qs = buildQueryString({
    workspace_id: params?.workspaceId,
    limit: params?.limit,
    offset: params?.offset,
  });
  return requestJson<ConversationListResponse>(`/conversations${qs}`);
}

export function getConversation(
  conversationId: string,
  params?: { limit?: number; offset?: number }
): Promise<ConversationDetailResponse> {
  const qs = buildQueryString({
    limit: params?.limit,
    offset: params?.offset,
  });
  return requestJson<ConversationDetailResponse>(
    `/conversations/${encodeURIComponent(conversationId)}${qs}`
  );
}

export function listConversationMessages(
  conversationId: string,
  params?: { limit?: number; offset?: number }
): Promise<MessageListResponse> {
  const qs = buildQueryString({
    limit: params?.limit,
    offset: params?.offset,
  });
  return requestJson<MessageListResponse>(
    `/conversations/${encodeURIComponent(conversationId)}/messages${qs}`
  );
}

export function continueConversation(
  conversationId: string,
  payload: ConversationMessagePayload
): Promise<AskResponse> {
  return requestJson<AskResponse>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export function updateConversation(
  conversationId: string,
  payload: ConversationUpdatePayload
): Promise<ConversationResponse> {
  return requestJson<ConversationResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    }
  );
}

export function deleteConversation(
  conversationId: string
): Promise<ConversationDeleteResponse> {
  return requestJson<ConversationDeleteResponse>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE" }
  );
}

export function uploadDocumentWithProgress(
  file: File,
  onProgress?: (percent: number) => void,
  workspaceId?: string | null
): Promise<DocumentUploadResponse> {
  return new Promise((resolve, reject) => {
    const qs = buildQueryString({ workspace_id: workspaceId });
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_V1}/documents/upload${qs}`);
    xhr.withCredentials = true;

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };

    xhr.onload = () => {
      try {
        const parsed = JSON.parse(xhr.responseText || "{}");
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(parsed as DocumentUploadResponse);
        } else {
          const msg = extractErrorMessage(parsed, `Upload failed (${xhr.status})`);
          if (xhr.status === 401 && onUnauthorizedHandler) {
            onUnauthorizedHandler();
          }
          reject(new ApiError(msg, xhr.status));
        }
      } catch {
        if (xhr.status === 401 && onUnauthorizedHandler) {
          onUnauthorizedHandler();
        }
        reject(new ApiError(`Upload failed (${xhr.status})`, xhr.status));
      }
    };

    xhr.onerror = () => {
      reject(
        new ApiError(
          "Network error while uploading file. Check that the backend server is running.",
          0
        )
      );
    };

    const formData = new FormData();
    formData.append("file", file);
    xhr.send(formData);
  });
}
