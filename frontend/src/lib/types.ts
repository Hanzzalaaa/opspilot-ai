/** Shapes of what the API returns: plain rows of the backend's tables. Decimals arrive as strings (numbers on SQLite). */

export type Json = Record<string, unknown>;
export type Decimal = string | number;

export interface Overview {
  candidates: number;
  leads: number;
  invoices: number;
  pending_approvals: number;
  executions: Record<string, number>;
  open_dead_letters: number;
  scheduled_actions: number;
  llm_cost_usd: Record<string, number>;
  llm_tokens: number;
}

export interface Approval {
  id: string;
  module: string;
  kind: string;
  entity_type: string;
  entity_id: string;
  title: string;
  payload: Json;
  actions: string[];
  required_role: string;
  status: string;
  decision: string | null;
  note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface Execution {
  id: string;
  workflow_key: string;
  module: string;
  entity_type: string | null;
  entity_id: string | null;
  status: string;
  attempts: number;
  error: string | null;
  cost_usd: Decimal;
  started_at: string;
  finished_at: string | null;
}

export interface WorkflowEvent {
  id: number;
  step: string;
  status: string;
  detail: Json;
  at: string;
}

export interface LlmUsage {
  id: number;
  module: string;
  purpose: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: Decimal;
  at: string;
}

export interface ExecutionDetail extends Execution {
  input: Json;
  result: Json;
  events: WorkflowEvent[];
  llm_usage: LlmUsage[];
}

export interface DeadLetter {
  id: string;
  execution_id: string;
  workflow_key: string;
  payload: Json;
  error: string;
  status: string;
  created_at: string;
}

export interface AuditRow {
  id: number;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  detail: Json;
  at: string;
}

export interface Notification {
  id: number;
  role: string;
  module: string;
  title: string;
  body: string;
  link: string | null;
  read: boolean;
  at: string;
}

export interface Integration {
  name: string;
  mode: string;
  status: string;
  detail: string;
}

export interface Workflow {
  key: string;
  name: string;
  module: string;
  enabled: boolean;
  config: Json;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  module: string;
  collection: string;
  chunks: number;
  created_at: string;
}

export interface ScheduledAction {
  id: string;
  module: string;
  kind: string;
  entity_type: string;
  entity_id: string;
  due_at: string;
  status: string;
  payload: Json;
  created_at: string;
}

export interface Conversation {
  id: string;
  channel: string;
  direction: string;
  subject: string;
  body: string;
  intent: string | null;
  meta: Json;
  at: string;
}

// ---------------------------------------------------------------- recruitment

export interface Job {
  id: string;
  title: string;
  description?: string;
  required_skills: string[];
  min_experience_years: number;
  employment_type: string;
  salary_min: Decimal | null;
  salary_max: Decimal | null;
  currency: string;
  interview_stages: string[];
  required_documents: string[];
  location: string;
  timezone: string;
  status: string;
  created_at: string;
}

export interface Candidate {
  id: string;
  job_id: string;
  name: string | null;
  email: string | null;
  phone: string | null;
  source: string;
  timezone: string | null;
  status: string;
  offered_slots: string[];
  created_at: string;
  processed_at: string | null;
}

export interface Evidence {
  requirement: string;
  status: string;
  evidence: string | null;
}

export interface Review {
  summary?: string;
  relevant_skills?: string[];
  relevant_experience?: string[];
  requirement_evidence?: Evidence[];
  missing_or_unclear?: string[];
  interview_questions?: string[];
  needs_recruiter_verification?: string[];
}

export interface Interview {
  id: string;
  stage: string;
  starts_at: string;
  ends_at: string;
  meeting_link: string | null;
  status: string;
}

export interface CandidateDetail extends Candidate {
  extracted: Json;
  review: Review;
  job: Job | null;
  interviews: Interview[];
  conversation: Conversation[];
}

export interface OnboardingTask {
  id: string;
  title: string;
  kind: string;
  status: string;
}

export interface Employee {
  id: string;
  name: string;
  email: string;
  title: string;
  employment_type: string;
  crm_owner_id: string | null;
  status: string;
  start_date: string | null;
  tasks?: OnboardingTask[];
  contracts?: Contract[];
}

// ---------------------------------------------------------------- sales

export interface Lead {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  company: string;
  website: string | null;
  title: string;
  source: string;
  timezone: string;
  consent_email: boolean;
  consent_voice: boolean;
  blacklisted: boolean;
  status: string;
  qualification: Json;
  next_action: Json;
  crm_id: string | null;
  created_at: string;
}

export interface Research {
  company?: string;
  industry?: string | null;
  website?: string | null;
  company_summary?: string;
  potential_use_cases?: string[];
  verified_facts?: unknown[];
  assumptions?: unknown[];
  source_urls?: string[];
  research_status?: string;
}

export interface Meeting {
  id: string;
  starts_at: string;
  ends_at: string;
  meeting_link: string | null;
  booked_via: string;
}

export interface Call {
  id: string;
  direction: string;
  status: string;
  transcript: { speaker?: string; text?: string; at_s?: number }[];
  tool_calls: { tool?: string; arguments?: Json; result?: Json; ms?: number }[];
  summary: string;
  outcome: string | null;
  cost_usd: Decimal;
  duration_s: number;
  started_at: string;
  ended_at: string | null;
}

export interface LeadDetail extends Lead {
  research: Research;
  conversation: Conversation[];
  meetings: Meeting[];
  calls: Call[];
  scheduled: ScheduledAction[];
}

export interface SalesReport {
  period_days: number;
  leads_processed: number;
  outreach_executed: { emails: number; calls: number };
  response_rate: number | null;
  meetings_booked: number;
  pending_follow_ups: number;
  cost_per_interaction_usd: number | null;
  cost_usd: { llm: number; voice: number };
  failed_executions: number;
  crm_updates_waiting: number;
}

// ---------------------------------------------------------------- finance

export interface Issue {
  rule: string;
  severity: string;
  message: string;
  expected: string | null;
  found: string | null;
}

export interface Invoice {
  id: string;
  invoice_number: string | null;
  vendor_name: string | null;
  invoice_date: string | null;
  due_date: string | null;
  currency: string | null;
  subtotal: Decimal | null;
  tax: Decimal | null;
  total: Decimal | null;
  line_items: Json[];
  validation_status: string;
  issues: Issue[];
  explanation: string;
  approval_status: string;
  approver_id: string | null;
  approved_at: string | null;
  duplicate_of: string | null;
  created_at: string;
}

export interface Trail {
  at: string;
  actor: string;
  action: string;
  detail: Json;
}

export interface InvoiceDetail extends Invoice {
  extracted: Json;
  audit_trail: Trail[];
}

export interface PayrollItem {
  id: string;
  employee_id: string;
  contract_version: number;
  currency: string;
  base_salary: Decimal;
  commission: Decimal;
  overtime: Decimal;
  reimbursements: Decimal;
  deductions: Decimal;
  net_payable: Decimal;
  status: string;
  notes: string[];
}

export interface PayrollRun {
  id: string;
  period: string;
  status: string;
  total: Decimal;
  approved_at: string | null;
  exported_at: string | null;
  created_at: string;
  items: PayrollItem[];
}

export interface Commission {
  id: string;
  employee_id: string;
  period: string;
  kind: string;
  deal_id: string;
  rule_version: string;
  deals_total: Decimal;
  amount: Decimal;
  status: string;
  created_at: string;
}

export interface Deal {
  id: string;
  crm_id: string;
  name: string;
  owner_id: string;
  amount: Decimal;
  currency: string;
  status: string;
  approved: boolean;
  closed_on: string;
}

export interface CommissionRule {
  version: string;
  description: string;
  tiers: { up_to: string | null; rate: string }[];
  effective_from: string;
}

export interface Contract {
  id: string;
  version: number;
  effective_from: string;
  base_salary: Decimal;
  currency: string;
  payment_cycle: string;
  overtime_rate: Decimal;
  commission_rule_version: string | null;
  deductions: Decimal;
}

export interface Vendor {
  id: string;
  name: string;
  approved: boolean;
  currency: string;
  contract_amount: Decimal | null;
  email: string | null;
}

export interface Timesheet {
  id: string;
  employee_id: string;
  period: string;
  regular_hours: Decimal;
  overtime_hours: Decimal;
  issues: string[];
  status: string;
  overtime_approved: boolean;
  created_at: string;
}

export interface Expense {
  id: string;
  employee_id: string;
  period: string;
  description: string;
  amount: Decimal;
  currency: string;
  status: string;
  created_at: string;
}
