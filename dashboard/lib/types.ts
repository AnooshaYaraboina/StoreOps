// Shapes returned by the StoreOps gateway (storeops/gateway/app.py). Verified against the live API.

export interface User {
  username: string;
  role: "admin" | "manager" | "staff" | "viewer" | string;
  can_approve: boolean;
  can_operate: boolean;
}

export interface LoginResponse {
  token: string;
  user: User;
}

export interface SalesTotals {
  units_now?: number;
  units_before?: number;
  revenue_now?: number;
  revenue_before?: number;
  units_change_pct?: number | null;
  revenue_change_pct?: number | null;
}

export interface Overview {
  open_tickets: number;
  low_stock: number;
  stocked_out: number;
  pending_approvals: number;
  executed_approvals: number;
  sales: SalesTotals;
  refunds_total: number;
  kill_switch: boolean;
}

export interface TrendPoint {
  day: string;
  units: number;
  revenue: number;
  sessions: number;
}

export interface SkuCompare {
  sku: string;
  category: string;
  units_now: number;
  units_before: number;
  units_change_pct: number | null;
  revenue_now: number;
  revenue_before: number;
  revenue_change_pct: number | null;
  sessions_change_pct: number | null;
  conversion_now: number | null;
  conversion_before: number | null;
}

export interface Compare {
  category: string | null;
  days: number;
  totals: SalesTotals;
  by_sku: SkuCompare[];
  [k: string]: unknown;
}

export interface StoreEvent {
  id?: string;
  kind: string;
  service: string | null;
  trace_id: string | null;
  ts: number;
  data: Record<string, unknown>;
}

export interface Delegation {
  agent: string;
  state: string;
  task_id: string | null;
  attempts: number | null;
  error: string | null;
  approval_id: string | null;
}

export interface CommandData {
  route?: string[];
  reason?: string;
  delegations?: Delegation[];
  pending_approvals?: string[];
  missing?: string[];
  specialist_data?: Record<string, Record<string, unknown>>;
  [k: string]: unknown;
}

export interface AgentResponse {
  answer: string;
  data: CommandData;
  state: string;
  task_id: string;
  context_id: string;
  trace_id: string;
  latency_ms: number;
}

export interface ApprovalAction {
  server: string;
  tool: string;
  label?: string;
  args: Record<string, unknown>;
}

export interface PurchaseOrderLine {
  sku: string;
  name?: string;
  qty: number;
  cost: number;
  on_hand?: number;
  days_of_cover?: number;
  stockout_date?: string | null;
  supplier?: string;
}

export interface ApprovalDetails {
  ticket_id?: string;
  order_id?: string;
  triage?: Record<string, unknown>;
  decision?: string;
  amount?: number;
  days_since_delivery?: number;
  draft_reply?: string;
  policy?: { answer?: string; citations?: string[] };
  purchase_orders?: PurchaseOrderLine[];
  total_cost?: number;
  sku?: string;
  old?: string;
  new?: string;
  subject?: string;
  body?: string;
  injection_flags?: string[];
  [k: string]: unknown;
}

export type ApprovalStatus = "pending" | "executing" | "executed" | "failed" | "rejected";

export interface Approval {
  id: string;
  agent: string;
  task_id: string;
  context_id: string | null;
  title: string;
  summary: string;
  actions: ApprovalAction[];
  risk: "low" | "medium" | "high" | string;
  details: ApprovalDetails | null;
  status: ApprovalStatus | string;
  created_at: number;
  decided_at: number | null;
  decided_by: string | null;
  note: string | null;
  trace_id: string | null;
  requested_for: string | null;
  outcome: { state?: string; text?: string; results?: unknown } | null;
}

export interface DecideResponse {
  id: string;
  status: string;
  outcome: { state?: string; text?: string; results?: unknown };
}

export interface Ticket {
  id: string;
  customer_id: string;
  order_id: string | null;
  subject: string;
  body: string;
  status: string;
  created_at: string;
  resolution: string | null;
}

export interface Order {
  id: string;
  customer_id: string;
  sku: string;
  qty: number;
  amount: number;
  status: string;
  created_at: string;
  delivered_at: string | null;
  refunded_amount: number;
}

export interface Refund {
  id: number;
  order_id: string;
  amount: number;
  reason: string;
  approval_id: string | null;
  created_at: string;
}

export interface StockRow {
  sku: string;
  category: string;
  on_hand: number;
  reorder_point: number;
  lead_time_days: number;
  daily_velocity: number;
  supplier: string;
  supplier_email: string;
  unit_cost: number;
  last_stockout: string | null;
  days_of_cover: number | null;
  below_reorder_point: boolean;
  stocked_out: boolean;
}

export interface PurchaseOrder {
  id?: number | string;
  sku: string;
  qty: number;
  supplier?: string;
  status?: string;
  cost?: number;
  total_cost?: number;
  approval_id?: string | null;
  created_at?: string;
  [k: string]: unknown;
}

export interface Product {
  sku: string;
  name: string;
  category: string;
  price: number;
  description: string;
  status: string;
  updated_at: string;
  approval_id: string | null;
}

export interface Review {
  id: string;
  sku: string;
  category: string;
  rating: number;
  title: string;
  body: string;
  created_at: string;
}

export interface OutboxEmail {
  id: number;
  to_addr: string;
  subject: string;
  body: string;
  kind: string;
  approval_id: string | null;
  sent_at: string;
  sent_by: string;
}

export interface AgentSkill {
  id: string;
  name: string;
  description?: string;
  tags?: string[];
  examples?: string[];
}

export interface AgentCard {
  name: string;
  description?: string;
  url?: string;
  version?: string;
  protocolVersion?: string;
  skills?: AgentSkill[];
  metadata?: { framework?: string; [k: string]: unknown };
  [k: string]: unknown;
}

export interface AgentInfo {
  name: string;
  url: string;
  status: "up" | "down" | "unreachable" | string;
  card?: AgentCard;
}

export interface McpTool {
  name: string;
  access: "read" | "write" | string;
  description?: string;
}

export interface McpServer {
  name: string;
  status: string;
  server?: string;
  tools: McpTool[];
}

export interface Permissions {
  mcp: Array<Record<string, string>>;
  a2a: Record<string, string[]>;
}

export interface SystemInfo {
  kill_switch: boolean;
  llm_provider: string;
  llm_model: string;
  limits: { timeout_s: number; max_steps: number; max_cost_usd: number };
  stock_check_interval_min: number;
}

export interface TraceSummary {
  trace_id: string;
  start: number;
  duration_ms: number;
  spans: number;
  errors: number;
  root: string;
  services: string[];
  llm_calls: number;
  cost_usd: number;
}

export interface Span {
  span_id: string;
  trace_id: string;
  parent_id: string | null;
  name: string;
  kind: string | null;
  service: string;
  start: number;
  end: number;
  duration_ms: number | null;
  status: string | null;
  attrs: Record<string, unknown>;
}

export interface AuditRow {
  id: number;
  ts: number;
  caller: string;
  user_name: string | null;
  tool: string;
  access: string;
  args: string;
  ok: number | boolean;
  error: string | null;
  approval_id: string | null;
  trace_id: string | null;
  server: string;
}

export interface KnowledgeSource {
  id: string;
  title: string;
  section: string;
  snippet: string;
  score: number;
}
