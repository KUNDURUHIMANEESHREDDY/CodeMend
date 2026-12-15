//! Data models matching the TypeScript store.ts schema.
//! All types derive Serialize/Deserialize for JSON API responses.

use serde::{Deserialize, Serialize};
use sqlx::types::chrono::{DateTime, Utc};
use uuid::Uuid;

// ============================================================================
// Enums
// ============================================================================

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "role", rename_all = "lowercase")]
pub enum Role {
    Member,
    Admin,
    Owner,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "pr_status", rename_all = "lowercase")]
pub enum PRStatus {
    Open,
    Closed,
    Merged,
    Draft,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "ci_status", rename_all = "lowercase")]
pub enum CIStatus {
    Pending,
    Passing,
    Failing,
    Error,
    Unknown,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "review_verdict", rename_all = "lowercase")]
pub enum ReviewVerdict {
    Approved,
    ChangesRequested,
    Commented,
    Pending,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "finding_severity", rename_all = "lowercase")]
pub enum FindingSeverity {
    Low,
    Medium,
    High,
    Blocker,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "finding_status", rename_all = "lowercase")]
pub enum FindingStatus {
    Open,
    Resolved,
    Dismissed,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "reviewer_type", rename_all = "lowercase")]
pub enum ReviewerType {
    Ai,
    Human,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "triage_column", rename_all = "lowercase")]
pub enum TriageColumn {
    Backlog,
    InReview,
    Approved,
    Merged,
    SafeToClose,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "verify_status", rename_all = "lowercase")]
pub enum VerifyStatus {
    Pending,
    Running,
    Passed,
    Failed,
    Error,
}

#[derive(Debug, Clone, Copy, Default, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "config_profile", rename_all = "lowercase")]
pub enum ConfigProfile {
    Quiet,
    #[default]
    Chill,
    Assertive,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "evidence_kind", rename_all = "lowercase")]
pub enum EvidenceKind {
    Screenshot,
    Video,
    Log,
    Assertion,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "integration_platform", rename_all = "lowercase")]
pub enum IntegrationPlatform {
    Slack,
    Discord,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "integration_status", rename_all = "lowercase")]
pub enum IntegrationStatus {
    Connected,
    Disconnected,
    Error,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "mcp_transport", rename_all = "lowercase")]
pub enum MCPTransport {
    Stdio,
    Sse,
    Http,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "mcp_server_status", rename_all = "lowercase")]
pub enum MCPServerStatus {
    Connected,
    Disconnected,
    Error,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "agent_session_status", rename_all = "lowercase")]
pub enum AgentSessionStatus {
    Running,
    Paused,
    Completed,
    Stopped,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "agent_step_type", rename_all = "lowercase")]
pub enum AgentStepType {
    Review,
    Propose,
    Apply,
    ReVerify,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "agent_step_status", rename_all = "lowercase")]
pub enum AgentStepStatus {
    Pending,
    Running,
    Completed,
    Failed,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "agent_patch_status", rename_all = "lowercase")]
pub enum AgentPatchStatus {
    Pending,
    Applied,
    Rejected,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "stack_status", rename_all = "lowercase")]
pub enum StackStatus {
    Open,
    Closed,
    Merged,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "labeler_match_on", rename_all = "lowercase")]
pub enum LabelerMatchOn {
    Title,
    Body,
    Author,
    Path,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "post_merge_action_type", rename_all = "lowercase")]
pub enum PostMergeActionType {
    NotifySlack,
    DeleteBranch,
    TagRelease,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "learning_source", rename_all = "lowercase")]
pub enum LearningSource {
    Cli,
    Ide,
    Web,
    Review,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, sqlx::Type)]
#[sqlx(type_name = "review_source", rename_all = "lowercase")]
pub enum ReviewSource {
    Cli,
    Ide,
    Web,
}

// ============================================================================
// Entities
// ============================================================================

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct User {
    pub id: Uuid,
    pub email: String,
    pub name: Option<String>,
    pub avatar_url: Option<String>,
    pub github_id: Option<String>,
    pub role: Role,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Organization {
    pub id: Uuid,
    pub name: String,
    pub slug: String,
    pub plan: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct OrganizationMember {
    pub id: Uuid,
    pub org_id: Uuid,
    pub user_id: Uuid,
    pub role: Role,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Repository {
    pub id: Uuid,
    pub org_id: Uuid,
    pub installation_id: String,
    pub repo_owner: String,
    pub repo_name: String,
    pub platform: String,
    pub auto_review: bool,
    pub review_profile: ConfigProfile,
    pub config_source: String,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct PullRequest {
    pub id: Uuid,
    pub repo_id: Uuid,
    pub platform_pr_number: i32,
    pub title: String,
    pub description: Option<String>,
    pub author_login: String,
    pub author_avatar_url: Option<String>,
    pub base_branch: String,
    pub head_branch: String,
    pub head_sha: String,
    pub status: PRStatus,
    pub mergeable: Option<bool>,
    pub ci_status: Option<CIStatus>,
    pub review_verdict: Option<ReviewVerdict>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
    pub merged_at: Option<DateTime<Utc>>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Review {
    pub id: Uuid,
    pub pr_id: Uuid,
    pub reviewer_type: ReviewerType,
    pub source: ReviewSource,
    pub summary: Option<String>,
    pub walkthrough_html: Option<String>,
    pub sequence_diagram: Option<String>,
    pub verdict: Option<ReviewVerdict>,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Finding {
    pub id: Uuid,
    pub review_id: Uuid,
    pub file_path: String,
    pub line_start: i32,
    pub line_end: i32,
    pub severity: FindingSeverity,
    pub category: String,
    pub message: String,
    pub suggestion_code: Option<String>,
    pub status: FindingStatus,
    pub ai_fix_applied: bool,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct TriageItem {
    pub id: Uuid,
    pub pr_id: Uuid,
    pub priority_score: f64,
    pub value_score: f64,
    pub risk_score: f64,
    pub effort_score: f64,
    pub overlap_flag: bool,
    pub staleness_flag: bool,
    pub skip_bot_comments: bool,
    pub suggested_reviewer_id: Option<Uuid>,
    pub column: TriageColumn,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct VerifyRun {
    pub id: Uuid,
    pub pr_id: Uuid,
    pub scenario_count: i32,
    pub passed_count: i32,
    pub failed_count: i32,
    pub status: VerifyStatus,
    pub evidence_url: Option<String>,
    pub execution_errors: serde_json::Value,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct VerifyEvidence {
    pub id: Uuid,
    pub verify_run_id: Uuid,
    pub kind: EvidenceKind,
    pub url: String,
    pub step_name: Option<String>,
    pub created_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct CIPipelineRun {
    pub id: Uuid,
    pub repo_id: Uuid,
    pub pr_id: Option<Uuid>,
    pub pipeline_name: String,
    pub branch: String,
    pub commit_sha: String,
    pub status: CIStatus,
    pub duration_seconds: Option<i32>,
    pub failure_reason: Option<String>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Integration {
    pub id: Uuid,
    pub org_id: Uuid,
    pub repo_id: Option<Uuid>,
    pub platform: IntegrationPlatform,
    pub webhook_url: String,
    pub channel: String,
    pub status: IntegrationStatus,
    pub notify_on_review: bool,
    pub notify_on_finding: bool,
    pub notify_on_ci_failure: bool,
    pub last_test_at: Option<DateTime<Utc>>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct MCPServer {
    pub id: Uuid,
    pub org_id: Uuid,
    pub name: String,
    pub description: Option<String>,
    pub transport: MCPTransport,
    pub command: Option<String>,
    pub args: Option<Vec<String>>,
    pub url: Option<String>,
    pub env: Option<serde_json::Value>,
    pub is_enabled: bool,
    pub status: MCPServerStatus,
    pub last_connected_at: Option<DateTime<Utc>>,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct LabelerRule {
    pub pattern: String,
    pub match_on: LabelerMatchOn,
    pub action: String, // "add" | "remove"
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Labeler {
    pub id: Uuid,
    pub org_id: Uuid,
    pub repo_id: Option<Uuid>,
    pub name: String,
    pub color: String,
    pub auto_apply: bool,
    pub enabled: bool,
    pub rules: serde_json::Value, // Vec<LabelerRule> stored as JSON
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct PostMergeAction {
    pub id: Uuid,
    pub org_id: Uuid,
    pub repo_id: Option<Uuid>,
    pub name: String,
    pub r#type: PostMergeActionType,
    pub enabled: bool,
    pub config: serde_json::Value,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct AgentSession {
    pub id: Uuid,
    pub pr_id: Uuid,
    pub status: AgentSessionStatus,
    pub current_step: i32,
    pub total_steps: i32,
    pub findings_resolved: i32,
    pub findings_total: i32,
    pub patches_applied: i32,
    pub patches_rejected: i32,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct AgentStep {
    pub id: Uuid,
    pub session_id: Uuid,
    pub step_type: AgentStepType,
    pub input_summary: Option<String>,
    pub output_summary: Option<String>,
    pub status: AgentStepStatus,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct AgentPatch {
    pub id: Uuid,
    pub session_id: Uuid,
    pub step_id: Uuid,
    pub file_path: String,
    pub original_code: Option<String>,
    pub proposed_code: Option<String>,
    pub status: AgentPatchStatus,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Configuration {
    pub id: Uuid,
    pub org_id: Option<Uuid>,
    pub repo_id: Option<Uuid>,
    pub yaml_content: String,
    pub profile: ConfigProfile,
    pub auto_review_rules: serde_json::Value,
    pub path_instructions: serde_json::Value,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Learning {
    pub id: Uuid,
    pub org_id: Uuid,
    pub repo_id: Option<Uuid>,
    pub title: String,
    pub content: String,
    pub source: LearningSource,
    pub applied_count: i32,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct Stack {
    pub id: Uuid,
    pub repo_id: Uuid,
    pub title: String,
    pub description: Option<String>,
    pub base_branch: String,
    pub status: StackStatus,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

#[derive(Debug, Clone, Serialize, Deserialize, sqlx::FromRow)]
pub struct StackPR {
    pub id: Uuid,
    pub stack_id: Uuid,
    pub pr_id: Uuid,
    pub position: i32,
    pub created_at: DateTime<Utc>,
}

// ============================================================================
// Request / Response types
// ============================================================================

#[derive(Debug, Deserialize)]
pub struct CreateRepositoryRequest {
    pub org_id: Uuid,
    pub installation_id: String,
    pub repo_owner: String,
    pub repo_name: String,
    #[serde(default = "default_web")]
    pub platform: String,
    #[serde(default = "default_true")]
    pub auto_review: bool,
    #[serde(default = "default_chill")]
    pub review_profile: ConfigProfile,
    #[serde(default = "default_web")]
    pub config_source: String,
}

#[derive(Debug, Serialize)]
pub struct ApiResponse<T> {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub data: Option<T>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

impl<T> ApiResponse<T> {
    pub fn ok(data: T) -> Self {
        Self { ok: true, data: Some(data), error: None }
    }

    pub fn error(message: String) -> Self {
        Self { ok: false, data: None, error: Some(message) }
    }
}

#[derive(Debug, Deserialize)]
pub struct LoginRequest {
    pub email: String,
}

#[derive(Debug, Serialize)]
pub struct LoginResponse {
    pub token: String,
    pub user: User,
}

#[derive(Debug, Serialize)]
pub struct AuthUser {
    pub id: Uuid,
    pub email: String,
    pub role: Role,
}

// Claims for JWT
#[derive(Debug, Serialize, Deserialize)]
pub struct Claims {
    pub sub: String, // user id
    pub exp: usize,
    pub iat: usize,
}

// Dashboard metrics response
#[derive(Debug, Serialize)]
pub struct DashboardMetrics {
    pub open_prs: i32,
    pub reviews_pending: i32,
    pub findings_open: i32,
    pub findings_resolved: i32,
    pub findings_dismissed: i32,
    pub merge_rate: String,
    pub total_prs: i32,
    pub merged_prs: i32,
    pub ide_reviews: i32,
    pub cli_reviews: i32,
    pub web_reviews: i32,
}

// ============================================================================
// Shared application state (injected via Extension)
// ============================================================================

#[derive(Debug, Clone)]
pub struct AppState {
    pub auth_config: crate::auth::AuthConfig,
    pub pool: crate::db::DbPool,
}

// ============================================================================
// Helper defaults
// ============================================================================

fn default_true() -> bool { true }
fn default_chill() -> ConfigProfile { ConfigProfile::Chill }
fn default_web() -> String { "web".into() }
