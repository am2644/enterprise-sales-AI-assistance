export type Role = "sales" | "analyst";

export type TraceStatus =
  | "ok"
  | "timeout"
  | "rate_limited"
  | "invalid_output"
  | "error";

export type MessageRole = "user" | "assistant" | "tool";

export type ProformaStatus = "open" | "void";

export interface User {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  branch: string;
  is_active: boolean;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface UserContext {
  user_id: number;
  username: string;
  role: Role;
  branch: string;
}

export interface TokenUsage {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
}

export interface ToolCallTrace {
  step: number;
  tool_name: string;
  arguments: unknown;
  status: string;
  duration_ms: number;
  result_preview: string | null;
  error: string | null;
}

export interface RetrievedDoc {
  doc_id: string;
  title: string;
  effective_from: string;
  effective_to: string | null;
  score: number;
  is_archived: boolean;
}

export interface ChatResponse {
  conversation_id: string;
  reply: string;
  trace_id: number;
  status: TraceStatus;
  latency_ms: number;
  token_usage: TokenUsage;
  tool_calls: ToolCallTrace[];
  retrieved_docs: RetrievedDoc[];
  applied_instruction_ids: number[];
}

export interface Conversation {
  id: string;
  user_id: number;
  branch: string;
  title: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: Conversation[];
  count: number;
}

export interface Message {
  id: number;
  conversation_id: string;
  role: MessageRole;
  content: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface Trace {
  id: number;
  conversation_id: string;
  user_id: number;
  branch: string;
  user_message: string;
  assistant_reply: string;
  tool_calls: ToolCallTrace[];
  retrieved_docs: RetrievedDoc[];
  applied_instruction_ids: number[];
  model_name: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  latency_ms: number;
  status: TraceStatus;
  error_detail: string | null;
  created_at: string;
}

export interface TraceListResponse {
  items: Trace[];
  count: number;
  total: number;
  limit: number;
  offset: number;
}

export interface ConversationDetailResponse {
  conversation: Conversation;
  messages: Message[];
  traces: Trace[];
}

export interface Proforma {
  id: number;
  customer_id: number;
  customer_name: string;
  branch: string;
  service_id: number;
  service_name: string;
  qty: number;
  unit_price_rial: number;
  discount_pct: number;
  gross_amount_rial: number;
  final_amount_rial: number;
  status: ProformaStatus;
  idempotency_key: string;
  created_by_user_id: number;
  created_at: string;
  voided_by_user_id: number | null;
  voided_at: string | null;
  void_reason: string | null;
}

export interface ProformaListResponse {
  items: Proforma[];
  count: number;
  metadata: {
    branch: string;
    currency: "IRR";
    policy_refs: string[];
  };
}

export interface Instruction {
  id: number;
  title: string;
  content: string;
  is_active: boolean;
  priority: number;
  created_at: string;
  updated_at: string;
}

export interface InstructionListResponse {
  items: Instruction[];
  count: number;
}

export interface InstructionCreate {
  title: string;
  content: string;
  priority: number;
  is_active?: boolean;
}

export interface InstructionUpdate {
  title?: string;
  content?: string;
  priority?: number;
  is_active?: boolean;
}
