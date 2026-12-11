export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
}

export interface DatabaseHealthResponse {
  postgres: "ok" | "unavailable";
  qdrant: "ok" | "unavailable";
}

export interface DocumentChunk {
  chunk_id: string;
  chunk_index: number;
  content: string;
  page_number: number | null;
  char_count: number;
}

export interface DocumentItem {
  id: string;
  workspace_id: string | null;
  title: string;
  original_filename: string;
  stored_filename: string;
  file_type: string;
  file_size: number;
  source_type: string;
  status: string;
  page_count: number;
  char_count: number;
  chunk_count: number;
  error_message: string | null;
  embedding_status: string;
  embedded_chunk_count: number;
  embedding_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentUploadResponse {
  document: DocumentItem;
  chunks_preview: DocumentChunk[];
}

export interface DocumentListResponse {
  items: DocumentItem[];
  total: number;
}

export interface DocumentDeleteResponse {
  id: string;
  deleted: boolean;
  message: string;
}

export interface SearchFilters {
  document_id?: string | null;
  workspace_id?: string | null;
  file_type?: string | null;
}

export interface SearchRequest {
  query: string;
  top_k?: number;
  score_threshold?: number | null;
  filters?: SearchFilters | null;
}

export interface SearchResultItem {
  chunk_id: string;
  document_id: string;
  document_name: string;
  content: string;
  page_number: number | null;
  chunk_index: number | null;
  score: number;
  metadata: Record<string, unknown>;
}

export interface SearchResponse {
  query: string;
  total_results: number;
  top_k: number;
  score_threshold: number | null;
  execution_time_ms: number;
  results: SearchResultItem[];
}

export interface ResponseConfig {
  top_k?: number;
  score_threshold?: number | null;
  response_style?: "concise" | "detailed";
  temperature?: number;
  max_tokens?: number;
  max_context_chars?: number;
}

export interface AskRequest {
  question: string;
  conversation_id?: string | null;
  filters?: SearchFilters | null;
  response_config?: ResponseConfig;
}

export interface SourceCitation {
  citation_id: number;
  document_id: string;
  document_name: string;
  chunk_id: string;
  page_number: number | null;
  supporting_text: string;
  score: number;
}

export interface RetrievalInfo {
  retrieved_count: number;
  selected_count: number;
  top_score: number | null;
  retrieval_time_ms: number;
}

export interface GenerationMetadata {
  provider: string;
  model: string;
  response_style: string;
  generation_time_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
}

export interface AskResponse {
  question: string;
  answer: string;
  sources: SourceCitation[];
  conversation_id: string;
  grounded: boolean;
  insufficient_context: boolean;
  retrieval_info: RetrievalInfo;
  generation_metadata: GenerationMetadata;
}

export interface UserProfile {
  id: string;
  full_name: string;
  email: string;
  is_active: boolean;
  created_at: string;
}

export interface RegisterPayload {
  full_name: string;
  email: string;
  password: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface ChangePasswordPayload {
  current_password: string;
  new_password: string;
}

export interface AuthResponse {
  user: UserProfile;
  token_type: string;
  expires_in_minutes: number;
  email_confirmation_required?: boolean;
  message: string;
}

export interface LogoutResponse {
  logged_out: boolean;
  message: string;
}

export interface ConversationRetrievalMetadata {
  grounded?: boolean;
  insufficient_context?: boolean;
  retrieval_info?: RetrievalInfo;
  generation_metadata?: GenerationMetadata;
}

export interface MessageResponse {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  citations: SourceCitation[];
  retrieval_metadata: ConversationRetrievalMetadata | null;
  created_at: string;
}

export interface ConversationResponse {
  id: string;
  owner_id: string;
  workspace_id: string | null;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: ConversationResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ConversationDetailResponse {
  conversation: ConversationResponse;
  messages: MessageResponse[];
  total_messages: number;
  limit: number;
  offset: number;
}

export interface MessageListResponse {
  items: MessageResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface ConversationCreatePayload {
  title?: string | null;
  workspace_id?: string | null;
}

export interface ConversationUpdatePayload {
  title?: string | null;
  workspace_id?: string | null;
}

export interface ConversationMessagePayload {
  question: string;
  filters?: SearchFilters | null;
  response_config?: ResponseConfig;
}

export interface ConversationDeleteResponse {
  deleted: boolean;
  conversation_id: string;
}
