/** Response shapes of the DataHub REST API (mirrors api/src/queries/catalog.ts). */

export const OBJECT_TYPES = ["TABLE", "COLUMN"] as const;
export const SENSITIVITIES = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"] as const;
export const SYNC_STATUSES = ["IN_SYNC", "PENDING_PUBLISH", "NOT_PUBLISHED", "DRIFTED", "UNDOCUMENTED", "ORPHANED"] as const;

export type ObjectType = (typeof OBJECT_TYPES)[number];
export type Sensitivity = (typeof SENSITIVITIES)[number];
export type SyncStatus = (typeof SYNC_STATUSES)[number];

export interface SearchItem {
  objectType: ObjectType;
  fullName: string;
  catalogName: string;
  schemaName: string;
  tableName: string;
  columnName: string | null;
  dataType: string | null;
  businessName: string | null;
  businessDefinition: string | null;
  definitionRestricted: boolean;
  dataDomain: string | null;
  dataOwner: string | null;
  sensitivity: Sensitivity | null;
  syncStatus: SyncStatus;
}

export interface SearchResult {
  items: SearchItem[];
  total: number;
  totalCapped: boolean;
  page: number;
  pageSize: number;
}

export interface SearchParams {
  q?: string;
  type?: ObjectType;
  domain?: string;
  schema?: string;
  sensitivity?: Sensitivity;
  status?: SyncStatus;
  page?: number;
  pageSize?: number;
}

export interface TableDetail {
  table: SearchItem & { tableType: string | null; ucComment: string | null; ucLastAltered: string | null;
                        definitionVersion: number | null };
  columns: Array<SearchItem & { ordinalPosition: number | null; ucComment: string | null;
                                definitionVersion: number | null }>;
}

export interface SyncRun {
  runId: number;
  mode: string;
  status: string;
  startedAt: string;
  finishedAt: string | null;
  counts: Record<string, number>;
  message: string | null;
}

export type Role = "BUSINESS_USER" | "DATA_ENGINEER" | "DATA_GOVERNANCE_OFFICER" | "ADMINISTRATOR";

/** The signed-in user (mirrors api/src/auth/routes.ts `publicUser`). */
export interface CurrentUser {
  userId: string;
  username: string;
  department: string;
  role: Role;
  canSeeRestricted: boolean;
  permissions: string[];
}

/** Change requests (mirrors api/src/workflow/service.ts). */
export const REQUEST_STATUSES = ["DRAFT", "PENDING_HOD_APPROVAL", "PENDING_APPROVAL", "APPROVED", "REJECTED",
                                 "WITHDRAWN", "PUBLISHING", "PUBLISHED", "PUBLISH_FAILED"] as const;
export type RequestStatus = (typeof REQUEST_STATUSES)[number];
export type RequestAction = "edit" | "submit" | "withdraw" | "approve" | "reject";

export interface GovernedValues {
  businessName: string;
  businessDefinition: string | null;      // null when hidden for the viewer's role
  sensitivity: Sensitivity;
  dataDomain?: string;
  dataOwner?: string;
}

export interface ChangeRequest {
  requestId: number;
  objectType: ObjectType;
  fullName: string;
  status: RequestStatus;
  version: number;
  baseVersion: number | null;
  currentValues: GovernedValues | null;
  proposedValues: GovernedValues;
  definitionRestricted: boolean;
  justification: string | null;
  requester: string;
  requesterId: string;
  reviewer: string | null;
  reviewComment: string | null;
  externalRef: string | null;
  createdAt: string;
  submittedAt: string | null;
  reviewedAt: string | null;
  allowedActions: RequestAction[];
  /** Head-of-department stage (ADR-040): username null when the request skipped it (top of the organisation). */
  hod: { username: string | null; routing: HodRouting | null; approvedAt: string | null; comment: string | null;
         /** E-mail asking the HOD to approve (ADR-041): status only. */
         email: { status: EmailStatus; sentAt: string | null } | null };
  publishJob: { jobId: number; status: PublishJobStatus; definitionVersion: number; attempts: number;
                lastError: string | null; createdAt: string; finishedAt: string | null } | null;
  history: Array<{ fromStatus: RequestStatus | null; toStatus: RequestStatus; actor: string | null;
                   comment: string | null; occurredAt: string }>;
}

export interface RequestSummary {
  requestId: number;
  objectType: ObjectType;
  fullName: string;
  status: RequestStatus;
  version: number;
  requester: string;
  reviewer: string | null;
  hod: string | null;
  createdAt: string;
  submittedAt: string | null;
  reviewedAt: string | null;
}

export interface RequestList { items: RequestSummary[]; total: number; page: number; pageSize: number }

export type HodRouting = "DEPARTMENT_HEAD" | "NEXT_HEAD_UP" | "TOP_OF_ORGANISATION";
export type EmailStatus = "PENDING" | "SENDING" | "SENT" | "FAILED" | "SKIPPED";
export type RequestScope = "mine" | "hod" | "review" | "all";

/**
 * GET /api/notifications (ADR-039, ADR-040, ADR-042), derived from change_requests: hodQueue for everyone (requests
 * waiting for me as head of department), reviewQueue for Data Governance Officers only (null otherwise), decisions on
 * my own requests that I have not dismissed yet.
 */
export interface QueueCount { pending: number; oldestSubmittedAt: string | null }
export interface DecisionItem {
  requestId: number; objectType: ObjectType; fullName: string; outcome: "APPROVED" | "REJECTED";
  stage: "HOD" | "GOVERNANCE"; decidedAt: string;
}
/** At most 5 items, newest first; `unseen` counts all of them. latestDecidedAt is echoed back to dismiss them. */
export interface Decisions { unseen: number; latestDecidedAt: string | null; items: DecisionItem[] }
export interface Notifications {
  hodQueue: QueueCount;
  reviewQueue: QueueCount | null;
  decisions: Decisions;
}

/** Publish jobs (mirrors api/src/publishing/routes.ts). */
export const PUBLISH_JOB_STATUSES = ["PENDING", "PUBLISHED", "SKIPPED_UNCHANGED", "SUPERSEDED", "FAILED"] as const;
export type PublishJobStatus = (typeof PUBLISH_JOB_STATUSES)[number];

export interface PublishJob {
  jobId: number;
  objectType: ObjectType;
  fullName: string;
  definitionVersion: number;
  status: PublishJobStatus;
  attempts: number;
  nextAttemptAt: string;
  lastError: string | null;
  previousComment: string | null;
  requestId: number | null;
  createdAt: string;
  finishedAt: string | null;
}

export interface PublishJobList {
  items: PublishJob[]; total: number; page: number; pageSize: number; counts: Record<PublishJobStatus, number>;
}

export interface Overview {
  counts: Record<ObjectType, Record<SyncStatus, number>>;
  facets: { domains: string[]; schemas: Array<{ catalogName: string; schemaName: string }>; sensitivities: Sensitivity[] };
  lastSync: SyncRun | null;
  lastSuccessfulSync: SyncRun | null;
}

/** Behaviour events (mirrors api/src/activity/routes.ts). The user is never sent: the API takes it from the session. */
export type ActivityEvent =
  | { actionType: "SEARCH"; keyword: string }
  | { actionType: "VIEW_TABLE" | "VIEW_COLUMN" | "CLICK_RECOMMENDATION"; fullName: string };

export interface ActivityTable {
  fullName: string;
  catalogName: string;
  schemaName: string;
  tableName: string;
  businessName: string | null;
  dataDomain: string | null;
  syncStatus: SyncStatus;
}
export interface RecentTable extends ActivityTable { lastViewedAt: string }
export interface PopularTable extends ActivityTable { viewers: number; views: number }
export interface PopularList { days: number; minViewers: number; items: PopularTable[] }

/** Precomputed recommendations (mirrors api/src/recommendations/routes.ts). */
export const REASON_CODES = ["SIMILAR_TO_VIEWED", "SIMILAR_CONTENT", "POPULAR_IN_DEPARTMENT", "POPULAR_IN_DOMAIN",
                             "POPULAR_OVERALL"] as const;
export type ReasonCode = (typeof REASON_CODES)[number];
export interface Recommendation extends ActivityTable {
  rank: number;
  strategy: "ITEM_CF" | "RULE" | "POPULAR";
  reason: { code: ReasonCode; table: string | null; tableBusinessName: string | null; domain: string | null };
}
export interface RecommendationList { generatedAt: string | null; items: Recommendation[] }

/** Metadata assistant answer (mirrors api/src/assistant/answerer.ts and routes.ts). */
export type AssistantBehaviour = "ANSWER" | "CLARIFY" | "NO_ANSWER";
export interface AssistantCitation {
  ref: number;
  objectType: ObjectType;
  fullName: string;
  tableFullName: string;
  businessName: string | null;
  score: number;
}
export interface AssistantAnswer {
  behaviour: AssistantBehaviour;
  answer: string;
  citations: AssistantCitation[];
  embeddingModel: string;
  embeddingLabel: string;
  answerer: string;
  /** The local LLM the API can use for /summarize (Phase 8c), or null when none is configured. */
  llmModel?: string | null;
}
/** Optional local-LLM rewrite of an ANSWER (mirrors api/src/assistant/llm.ts); text is null unless status is OK. */
export interface AssistantGeneration {
  status: "OK" | "REJECTED" | "TIMEOUT" | "UNAVAILABLE" | "BUSY";
  text: string | null;
  model: string;
  reason?: string;
  ms: number;
}
export interface AssistantSummary extends AssistantAnswer { generation: AssistantGeneration | null }
