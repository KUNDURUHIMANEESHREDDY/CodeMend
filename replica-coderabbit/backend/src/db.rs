//! Database connection and queries using sqlx with PostgreSQL (Supabase).

use crate::models::*;
use chrono::{DateTime, Utc};
use sqlx::postgres::PgPoolOptions;
use sqlx::Row;
use std::collections::HashMap;
use std::time::Duration;
use uuid::Uuid;

pub type DbPool = sqlx::postgres::PgPool;

pub async fn connect(database_url: &str) -> Result<DbPool, sqlx::Error> {
    PgPoolOptions::new()
        .max_connections(10)
        .acquire_timeout(Duration::from_secs(30))
        .connect(database_url)
        .await
}

// ============================================================================
// User queries
// ============================================================================

pub async fn get_user(pool: &DbPool, id: &Uuid) -> Result<Option<User>, sqlx::Error> {
    sqlx::query_as::<_, User>("SELECT * FROM users WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn get_user_by_email(pool: &DbPool, email: &str) -> Result<Option<User>, sqlx::Error> {
    sqlx::query_as::<_, User>("SELECT * FROM users WHERE email = $1")
        .bind(email)
        .fetch_optional(pool)
        .await
}

pub async fn create_user(
    pool: &DbPool,
    email: &str,
    name: Option<&str>,
    role: Role,
) -> Result<User, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, User>(
        r#"
        INSERT INTO users (id, email, name, avatar_url, github_id, role, created_at, updated_at)
        VALUES ($1, $2, $3, NULL, NULL, $4, $5, $5)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(email)
    .bind(name)
    .bind(role)
    .bind(now)
    .fetch_one(pool)
    .await
}

// ============================================================================
// API key queries
// ============================================================================

pub async fn create_api_key(
    pool: &DbPool,
    user_id: &Uuid,
    key_hash: &str,
    name: &str,
) -> Result<String, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    // Return the plaintext key (caller generates it); store only the hash
    let plaintext = format!("sk_{}", Uuid::new_v4().to_string().replace('-', ""));
    sqlx::query(
        r#"
        INSERT INTO api_keys (id, user_id, key_hash, name, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $5)
        "#,
    )
    .bind(id)
    .bind(user_id)
    .bind(key_hash)
    .bind(name)
    .bind(now)
    .execute(pool)
    .await?;
    Ok(plaintext)
}

pub async fn list_api_keys(
    pool: &DbPool,
    user_id: &Uuid,
) -> Result<Vec<(Uuid, String, Option<chrono::DateTime<Utc>>)>, sqlx::Error> {
    let rows = sqlx::query(
        r#"
        SELECT id, name, last_used_at FROM api_keys WHERE user_id = $1 ORDER BY created_at DESC
        "#,
    )
    .bind(user_id)
    .fetch_all(pool)
    .await?;
    Ok(rows
        .into_iter()
        .map(|r| {
            let id: Uuid = r.try_get("id").unwrap_or_default();
            let name: String = r.try_get("name").unwrap_or_default();
            let last_used_at: Option<DateTime<Utc>> = r.try_get("last_used_at").ok().flatten();
            (id, name, last_used_at)
        })
        .collect())
}

pub async fn delete_api_key(
    pool: &DbPool,
    id: &Uuid,
) -> Result<bool, sqlx::Error> {
    let result = sqlx::query(
        r#"
        DELETE FROM api_keys WHERE id = $1
        "#,
    )
    .bind(id)
    .execute(pool)
    .await?;
    Ok(result.rows_affected() > 0)
}

pub async fn get_api_key_by_hash(
    pool: &DbPool,
    key_hash: &str,
) -> Result<Option<(Uuid, Uuid)>, sqlx::Error> {
    let row = sqlx::query(
        r#"
        SELECT id, user_id FROM api_keys WHERE key_hash = $1
        "#,
    )
    .bind(key_hash)
    .fetch_optional(pool)
    .await?;
    Ok(row.map(|r| {
        let id: Uuid = r.try_get("id").unwrap_or_default();
        let user_id: Uuid = r.try_get("user_id").unwrap_or_default();
        (id, user_id)
    }))
}

// ============================================================================
// Organization queries
// ============================================================================

pub async fn list_organizations(pool: &DbPool) -> Result<Vec<Organization>, sqlx::Error> {
    sqlx::query_as::<_, Organization>("SELECT * FROM organizations ORDER BY created_at DESC")
        .fetch_all(pool)
        .await
}

pub async fn create_organization(
    pool: &DbPool,
    name: &str,
    slug: &str,
    plan: &str,
) -> Result<Organization, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, Organization>(
        r#"
        INSERT INTO organizations (id, name, slug, plan, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $5)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(name)
    .bind(slug)
    .bind(plan)
    .bind(now)
    .fetch_one(pool)
    .await
}

// ============================================================================
// Repository queries
// ============================================================================

pub async fn list_repositories(
    pool: &DbPool,
    org_id: Option<Uuid>,
) -> Result<Vec<Repository>, sqlx::Error> {
    match org_id {
        Some(org_id) => {
            sqlx::query_as::<_, Repository>("SELECT * FROM repositories WHERE org_id = $1 ORDER BY created_at DESC")
                .bind(org_id)
                .fetch_all(pool)
                .await
        }
        None => {
            sqlx::query_as::<_, Repository>("SELECT * FROM repositories ORDER BY created_at DESC")
                .fetch_all(pool)
                .await
        }
    }
}

pub async fn get_repository(pool: &DbPool, id: &Uuid) -> Result<Option<Repository>, sqlx::Error> {
    sqlx::query_as::<_, Repository>("SELECT * FROM repositories WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn get_repository_by_owner_name(
    pool: &DbPool,
    owner: &str,
    name: &str,
) -> Result<Option<Repository>, sqlx::Error> {
    sqlx::query_as::<_, Repository>("SELECT * FROM repositories WHERE repo_owner = $1 AND repo_name = $2")
        .bind(owner)
        .bind(name)
        .fetch_optional(pool)
        .await
}

pub async fn create_repository(
    pool: &DbPool,
    org_id: Uuid,
    installation_id: &str,
    repo_owner: &str,
    repo_name: &str,
    platform: &str,
    auto_review: bool,
    review_profile: ConfigProfile,
    config_source: &str,
) -> Result<Repository, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, Repository>(
        r#"
        INSERT INTO repositories (id, org_id, installation_id, repo_owner, repo_name, platform, auto_review, review_profile, config_source, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $10)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(org_id)
    .bind(installation_id)
    .bind(repo_owner)
    .bind(repo_name)
    .bind(platform)
    .bind(auto_review)
    .bind(review_profile)
    .bind(config_source)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn update_repository(
    pool: &DbPool,
    id: &Uuid,
    auto_review: Option<bool>,
    review_profile: Option<ConfigProfile>,
) -> Result<Option<Repository>, sqlx::Error> {
    let now = chrono::Utc::now();
    match (auto_review, review_profile) {
        (Some(ar), Some(rp)) => {
            sqlx::query_as::<_, Repository>(
                r#"
                UPDATE repositories SET auto_review = $1, review_profile = $2, updated_at = $3
                WHERE id = $4 RETURNING *
                "#,
            )
            .bind(ar)
            .bind(rp)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (Some(ar), None) => {
            sqlx::query_as::<_, Repository>(
                r#"
                UPDATE repositories SET auto_review = $1, updated_at = $2
                WHERE id = $3 RETURNING *
                "#,
            )
            .bind(ar)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (None, Some(rp)) => {
            sqlx::query_as::<_, Repository>(
                r#"
                UPDATE repositories SET review_profile = $1, updated_at = $2
                WHERE id = $3 RETURNING *
                "#,
            )
            .bind(rp)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (None, None) => Ok(None),
    }
}

// ============================================================================
// Pull Request queries
// ============================================================================

pub async fn list_pull_requests(
    pool: &DbPool,
    repo_id: Option<Uuid>,
    status: Option<PRStatus>,
) -> Result<Vec<PullRequest>, sqlx::Error> {
    match (repo_id, status) {
        (Some(repo_id), Some(status)) => {
            sqlx::query_as::<_, PullRequest>(
                "SELECT * FROM pull_requests WHERE repo_id = $1 AND status = $2 ORDER BY platform_pr_number DESC"
            )
            .bind(repo_id)
            .bind(status)
            .fetch_all(pool)
            .await
        }
        (Some(repo_id), None) => {
            sqlx::query_as::<_, PullRequest>(
                "SELECT * FROM pull_requests WHERE repo_id = $1 ORDER BY platform_pr_number DESC"
            )
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        (None, Some(status)) => {
            sqlx::query_as::<_, PullRequest>(
                "SELECT * FROM pull_requests WHERE status = $1 ORDER BY platform_pr_number DESC"
            )
            .bind(status)
            .fetch_all(pool)
            .await
        }
        (None, None) => {
            sqlx::query_as::<_, PullRequest>(
                "SELECT * FROM pull_requests ORDER BY platform_pr_number DESC"
            )
            .fetch_all(pool)
            .await
        }
    }
}

pub async fn get_pull_request(pool: &DbPool, id: &Uuid) -> Result<Option<PullRequest>, sqlx::Error> {
    sqlx::query_as::<_, PullRequest>("SELECT * FROM pull_requests WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn get_pull_request_by_repo_number(
    pool: &DbPool,
    repo_id: &Uuid,
    number: i32,
) -> Result<Option<PullRequest>, sqlx::Error> {
    sqlx::query_as::<_, PullRequest>(
        "SELECT * FROM pull_requests WHERE repo_id = $1 AND platform_pr_number = $2"
    )
    .bind(repo_id)
    .bind(number)
    .fetch_optional(pool)
    .await
}

pub async fn create_pull_request(
    pool: &DbPool,
    repo_id: Uuid,
    platform_pr_number: i32,
    title: &str,
    description: Option<&str>,
    author_login: &str,
    author_avatar_url: Option<&str>,
    base_branch: &str,
    head_branch: &str,
    head_sha: &str,
    status: PRStatus,
) -> Result<PullRequest, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, PullRequest>(
        r#"
        INSERT INTO pull_requests (id, repo_id, platform_pr_number, title, description, author_login, author_avatar_url, base_branch, head_branch, head_sha, status, created_at, updated_at, merged_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $12, NULL)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(repo_id)
    .bind(platform_pr_number)
    .bind(title)
    .bind(description)
    .bind(author_login)
    .bind(author_avatar_url)
    .bind(base_branch)
    .bind(head_branch)
    .bind(head_sha)
    .bind(status)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn update_pull_request(
    pool: &DbPool,
    id: &Uuid,
    title: Option<&str>,
    description: Option<&str>,
    author_login: Option<&str>,
    head_sha: Option<&str>,
    base_branch: Option<&str>,
    head_branch: Option<&str>,
    status: Option<PRStatus>,
    merged_at: Option<DateTime<Utc>>,
    review_verdict: Option<ReviewVerdict>,
) -> Result<Option<PullRequest>, sqlx::Error> {
    let now = chrono::Utc::now();
    // Build dynamic update
    let mut query = String::from("UPDATE pull_requests SET updated_at = $1");
    let mut param_count: i32 = 2;

    if let Some(t) = title {
        query.push_str(&format!(", title = ${}", param_count));
        param_count += 1;
    }
    if let Some(d) = description {
        query.push_str(&format!(", description = ${}", param_count));
        param_count += 1;
    }
    if let Some(a) = author_login {
        query.push_str(&format!(", author_login = ${}", param_count));
        param_count += 1;
    }
    if let Some(s) = head_sha {
        query.push_str(&format!(", head_sha = ${}", param_count));
        param_count += 1;
    }
    if let Some(b) = base_branch {
        query.push_str(&format!(", base_branch = ${}", param_count));
        param_count += 1;
    }
    if let Some(b) = head_branch {
        query.push_str(&format!(", head_branch = ${}", param_count));
        param_count += 1;
    }
    if let Some(s) = status {
        query.push_str(&format!(", status = ${}", param_count));
        param_count += 1;
    }
    if let Some(m) = merged_at {
        query.push_str(&format!(", merged_at = ${}", param_count));
        param_count += 1;
    }
    if let Some(v) = review_verdict {
        query.push_str(&format!(", review_verdict = ${}", param_count));
        param_count += 1;
    }

    query.push_str(&format!(" WHERE id = ${} RETURNING *", param_count));

    let q = sqlx::query_as::<_, PullRequest>(&query)
        .bind(now);

    // We can't easily bind dynamic params, so use a simpler approach:
    // Just update the fields that are provided using separate queries or a match
    drop(q);

    // Fallback: use a match on which fields are set
    match (title, description, author_login, head_sha, base_branch, head_branch, status, merged_at, review_verdict) {
        (Some(t), Some(d), Some(a), Some(s), Some(b), Some(hb), Some(st), Some(m), Some(v)) => {
            sqlx::query_as::<_, PullRequest>(
                r#"
                UPDATE pull_requests SET title = $1, description = $2, author_login = $3, head_sha = $4,
                    base_branch = $5, head_branch = $6, status = $7, merged_at = $8, review_verdict = $9, updated_at = $10
                WHERE id = $11 RETURNING *
                "#,
            )
            .bind(t).bind(d).bind(a).bind(s).bind(b).bind(hb).bind(st).bind(m).bind(v).bind(now).bind(id)
            .fetch_optional(pool).await
        }
        _ => {
            // Simplest path: fetch then update individually via SQL
            let existing = get_pull_request(pool, id).await?;
            let mut pr = match existing {
                Some(p) => p,
                None => return Ok(None),
            };
            if let Some(t) = title { pr.title = t.to_string(); }
            if let Some(d) = description { pr.description = Some(d.to_string()); }
            if let Some(a) = author_login { pr.author_login = a.to_string(); }
            if let Some(s) = head_sha { pr.head_sha = s.to_string(); }
            if let Some(b) = base_branch { pr.base_branch = b.to_string(); }
            if let Some(b) = head_branch { pr.head_branch = b.to_string(); }
            if let Some(s) = status { pr.status = s; }
            if let Some(m) = merged_at { pr.merged_at = Some(m); }
            if let Some(v) = review_verdict { pr.review_verdict = Some(v); }
            pr.updated_at = now;

            sqlx::query_as::<_, PullRequest>(
                r#"
                UPDATE pull_requests SET title = $1, description = $2, author_login = $3, head_sha = $4,
                    base_branch = $5, head_branch = $6, status = $7, merged_at = $8, review_verdict = $9, updated_at = $10
                WHERE id = $11 RETURNING *
                "#,
            )
            .bind(pr.title).bind(pr.description).bind(pr.author_login).bind(pr.head_sha)
            .bind(pr.base_branch).bind(pr.head_branch).bind(pr.status).bind(pr.merged_at)
            .bind(pr.review_verdict).bind(now).bind(id)
            .fetch_optional(pool).await
        }
    }
}

// ============================================================================
// Review queries
// ============================================================================

pub async fn list_reviews_by_pr(pool: &DbPool, pr_id: &Uuid) -> Result<Vec<Review>, sqlx::Error> {
    sqlx::query_as::<_, Review>(
        "SELECT * FROM reviews WHERE pr_id = $1 ORDER BY created_at DESC"
    )
    .bind(pr_id)
    .fetch_all(pool)
    .await
}

pub async fn create_review(
    pool: &DbPool,
    pr_id: Uuid,
    reviewer_type: ReviewerType,
    source: ReviewSource,
    summary: Option<&str>,
    verdict: Option<ReviewVerdict>,
) -> Result<Review, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, Review>(
        r#"
        INSERT INTO reviews (id, pr_id, reviewer_type, source, summary, walkthrough_html, sequence_diagram, verdict, created_at)
        VALUES ($1, $2, $3, $4, $5, NULL, NULL, $6, $7)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(pr_id)
    .bind(reviewer_type)
    .bind(source)
    .bind(summary)
    .bind(verdict)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn update_review(
    pool: &DbPool,
    id: &Uuid,
    summary: Option<&str>,
    verdict: Option<ReviewVerdict>,
) -> Result<Option<Review>, sqlx::Error> {
    let existing = sqlx::query_as::<_, Review>("SELECT * FROM reviews WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut review = match existing {
        Some(r) => r,
        None => return Ok(None),
    };
    if let Some(s) = summary { review.summary = Some(s.to_string()); }
    if let Some(v) = verdict { review.verdict = Some(v); }

    sqlx::query_as::<_, Review>(
        r#"
        UPDATE reviews SET summary = $1, verdict = $2
        WHERE id = $3 RETURNING *
        "#,
    )
    .bind(review.summary).bind(review.verdict).bind(id)
    .fetch_optional(pool)
    .await
}

// ============================================================================
// Finding queries
// ============================================================================

pub async fn list_findings_by_review(pool: &DbPool, review_id: &Uuid) -> Result<Vec<Finding>, sqlx::Error> {
    sqlx::query_as::<_, Finding>(
        "SELECT * FROM findings WHERE review_id = $1 ORDER BY line_start ASC"
    )
    .bind(review_id)
    .fetch_all(pool)
    .await
}

pub async fn update_finding(
    pool: &DbPool,
    id: &Uuid,
    status: Option<FindingStatus>,
    ai_fix_applied: Option<bool>,
) -> Result<Option<Finding>, sqlx::Error> {
    let existing = sqlx::query_as::<_, Finding>("SELECT * FROM findings WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut f = match existing {
        Some(f) => f,
        None => return Ok(None),
    };
    if let Some(s) = status { f.status = s; }
    if let Some(a) = ai_fix_applied { f.ai_fix_applied = a; }

    sqlx::query_as::<_, Finding>(
        r#"
        UPDATE findings SET status = $1, ai_fix_applied = $2
        WHERE id = $3 RETURNING *
        "#,
    )
    .bind(f.status).bind(f.ai_fix_applied).bind(id)
    .fetch_optional(pool)
    .await
}

// ============================================================================
// Triage queries
// ============================================================================

pub async fn list_triage_items(
    pool: &DbPool,
    column: Option<TriageColumn>,
    repo_id: Option<Uuid>,
) -> Result<Vec<TriageItem>, sqlx::Error> {
    match (column, repo_id) {
        (Some(col), Some(repo_id)) => {
            sqlx::query_as::<_, TriageItem>(
                r#"
                SELECT t.* FROM triage_items t
                JOIN pull_requests pr ON t.pr_id = pr.id
                WHERE t.column = $1 AND pr.repo_id = $2
                ORDER BY t.priority_score DESC
                "#,
            )
            .bind(col)
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        (Some(col), None) => {
            sqlx::query_as::<_, TriageItem>(
                "SELECT * FROM triage_items WHERE column = $1 ORDER BY priority_score DESC"
            )
            .bind(col)
            .fetch_all(pool)
            .await
        }
        (None, Some(repo_id)) => {
            sqlx::query_as::<_, TriageItem>(
                r#"
                SELECT t.* FROM triage_items t
                JOIN pull_requests pr ON t.pr_id = pr.id
                WHERE pr.repo_id = $1
                ORDER BY t.priority_score DESC
                "#,
            )
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        (None, None) => {
            sqlx::query_as::<_, TriageItem>(
                "SELECT * FROM triage_items ORDER BY priority_score DESC"
            )
            .fetch_all(pool)
            .await
        }
    }
}

pub async fn update_triage_item(
    pool: &DbPool,
    id: &Uuid,
    column: Option<TriageColumn>,
    skip_bot_comments: Option<bool>,
) -> Result<Option<TriageItem>, sqlx::Error> {
    let now = chrono::Utc::now();
    match (column, skip_bot_comments) {
        (Some(col), Some(sbc)) => {
            sqlx::query_as::<_, TriageItem>(
                r#"
                UPDATE triage_items SET column = $1, skip_bot_comments = $2, updated_at = $3
                WHERE id = $4 RETURNING *
                "#,
            )
            .bind(col)
            .bind(sbc)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (Some(col), None) => {
            sqlx::query_as::<_, TriageItem>(
                r#"
                UPDATE triage_items SET column = $1, updated_at = $2
                WHERE id = $3 RETURNING *
                "#,
            )
            .bind(col)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (None, Some(sbc)) => {
            sqlx::query_as::<_, TriageItem>(
                r#"
                UPDATE triage_items SET skip_bot_comments = $1, updated_at = $2
                WHERE id = $3 RETURNING *
                "#,
            )
            .bind(sbc)
            .bind(now)
            .bind(id)
            .fetch_optional(pool)
            .await
        }
        (None, None) => Ok(None),
    }
}

// ============================================================================
// Dashboard metrics
// ============================================================================

pub async fn get_dashboard_metrics(
    pool: &DbPool,
    _org_id: Option<Uuid>,
    repo_id: Option<Uuid>,
) -> Result<crate::models::DashboardMetrics, sqlx::Error> {
    let prs = match repo_id {
        Some(repo_id) => list_pull_requests(pool, Some(repo_id), None).await?,
        None => list_pull_requests(pool, None, None).await?,
    };

    let open_prs = prs.iter().filter(|p| p.status == PRStatus::Open).count() as i32;
    let merged_prs = prs.iter().filter(|p| p.status == PRStatus::Merged).count() as i32;

    let mut reviews_pending = 0;
    let mut findings_open = 0;
    let mut findings_resolved = 0;
    let mut findings_dismissed = 0;
    let mut ide_reviews = 0;
    let mut cli_reviews = 0;
    let mut web_reviews = 0;

    for pr in &prs {
        let reviews = list_reviews_by_pr(pool, &pr.id).await?;
        for review in &reviews {
            if review.verdict == Some(ReviewVerdict::Pending) {
                reviews_pending += 1;
            }
            match review.source {
                ReviewSource::Ide => ide_reviews += 1,
                ReviewSource::Cli => cli_reviews += 1,
                ReviewSource::Web => web_reviews += 1,
            }
            let findings = list_findings_by_review(pool, &review.id).await?;
            for f in &findings {
                match f.status {
                    FindingStatus::Open => findings_open += 1,
                    FindingStatus::Resolved => findings_resolved += 1,
                    FindingStatus::Dismissed => findings_dismissed += 1,
                }
            }
        }
    }

    let total_decided = merged_prs + (prs.len() as i32 - open_prs - merged_prs).max(0);
    let merge_rate = if total_decided > 0 {
        format!("{}%", (merged_prs as f64 / total_decided as f64 * 100.0).round() as i32)
    } else {
        "0%".to_string()
    };

    Ok(crate::models::DashboardMetrics {
        open_prs,
        reviews_pending,
        findings_open,
        findings_resolved,
        findings_dismissed,
        merge_rate,
        total_prs: prs.len() as i32,
        merged_prs,
        ide_reviews,
        cli_reviews,
        web_reviews,
    })
}

// ============================================================================
// Integration queries
// ============================================================================

pub async fn list_integrations(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
) -> Result<Vec<Integration>, sqlx::Error> {
    match repo_id {
        Some(repo_id) => {
            sqlx::query_as::<_, Integration>(
                "SELECT * FROM integrations WHERE org_id = $1 AND repo_id = $2 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        None => {
            sqlx::query_as::<_, Integration>(
                "SELECT * FROM integrations WHERE org_id = $1 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .fetch_all(pool)
            .await
        }
    }
}

pub async fn create_integration(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
    platform: IntegrationPlatform,
    webhook_url: &str,
    channel: &str,
    notify_on_review: bool,
    notify_on_finding: bool,
    notify_on_ci_failure: bool,
) -> Result<Integration, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, Integration>(
        r#"
        INSERT INTO integrations (id, org_id, repo_id, platform, webhook_url, channel, notify_on_review, notify_on_finding, notify_on_ci_failure, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $10)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(org_id)
    .bind(repo_id)
    .bind(platform)
    .bind(webhook_url)
    .bind(channel)
    .bind(notify_on_review)
    .bind(notify_on_finding)
    .bind(notify_on_ci_failure)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn get_integration(
    pool: &DbPool,
    id: &Uuid,
) -> Result<Option<Integration>, sqlx::Error> {
    sqlx::query_as::<_, Integration>("SELECT * FROM integrations WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn update_integration(
    pool: &DbPool,
    id: &Uuid,
    webhook_url: Option<&str>,
    channel: Option<&str>,
    status: Option<IntegrationStatus>,
    notify_on_review: Option<bool>,
    notify_on_finding: Option<bool>,
    notify_on_ci_failure: Option<bool>,
) -> Result<Option<Integration>, sqlx::Error> {
    let now = chrono::Utc::now();
    // Simple approach: fetch existing, update fields, write back
    let existing = sqlx::query_as::<_, Integration>("SELECT * FROM integrations WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut int = match existing {
        Some(i) => i,
        None => return Ok(None),
    };
    if let Some(u) = webhook_url { int.webhook_url = u.to_string(); }
    if let Some(c) = channel { int.channel = c.to_string(); }
    if let Some(s) = status { int.status = s; }
    if let Some(n) = notify_on_review { int.notify_on_review = n; }
    if let Some(n) = notify_on_finding { int.notify_on_finding = n; }
    if let Some(n) = notify_on_ci_failure { int.notify_on_ci_failure = n; }
    int.updated_at = now;

    sqlx::query_as::<_, Integration>(
        r#"
        UPDATE integrations SET webhook_url = $1, channel = $2, status = $3, notify_on_review = $4,
            notify_on_finding = $5, notify_on_ci_failure = $6, updated_at = $7
        WHERE id = $8 RETURNING *
        "#,
    )
    .bind(int.webhook_url).bind(int.channel).bind(int.status).bind(int.notify_on_review)
    .bind(int.notify_on_finding).bind(int.notify_on_ci_failure).bind(now).bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn delete_integration(
    pool: &DbPool,
    id: &Uuid,
) -> Result<bool, sqlx::Error> {
    let result = sqlx::query("DELETE FROM integrations WHERE id = $1")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(result.rows_affected() > 0)
}

// ============================================================================
// Labeler queries
// ============================================================================

pub async fn list_labelers(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
) -> Result<Vec<Labeler>, sqlx::Error> {
    match repo_id {
        Some(repo_id) => {
            sqlx::query_as::<_, Labeler>(
                "SELECT * FROM labelers WHERE org_id = $1 AND repo_id = $2 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        None => {
            sqlx::query_as::<_, Labeler>(
                "SELECT * FROM labelers WHERE org_id = $1 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .fetch_all(pool)
            .await
        }
    }
}

pub async fn create_labeler(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
    name: &str,
    color: &str,
    auto_apply: bool,
    enabled: bool,
    rules: Vec<LabelerRule>,
) -> Result<Labeler, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    let rules_json = serde_json::to_value(&rules).unwrap_or(serde_json::Value::Array(vec![]));
    sqlx::query_as::<_, Labeler>(
        r#"
        INSERT INTO labelers (id, org_id, repo_id, name, color, auto_apply, enabled, rules, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $9)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(org_id)
    .bind(repo_id)
    .bind(name)
    .bind(color)
    .bind(auto_apply)
    .bind(enabled)
    .bind(rules_json)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn get_labeler(
    pool: &DbPool,
    id: &Uuid,
) -> Result<Option<Labeler>, sqlx::Error> {
    sqlx::query_as::<_, Labeler>("SELECT * FROM labelers WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn update_labeler(
    pool: &DbPool,
    id: &Uuid,
    name: Option<&str>,
    color: Option<&str>,
    auto_apply: Option<bool>,
    enabled: Option<bool>,
    rules: Option<&[LabelerRule]>,
) -> Result<Option<Labeler>, sqlx::Error> {
    let existing = sqlx::query_as::<_, Labeler>("SELECT * FROM labelers WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut labeler = match existing {
        Some(l) => l,
        None => return Ok(None),
    };
    if let Some(n) = name { labeler.name = n.to_string(); }
    if let Some(c) = color { labeler.color = c.to_string(); }
    if let Some(a) = auto_apply { labeler.auto_apply = a; }
    if let Some(e) = enabled { labeler.enabled = e; }
    if let Some(r) = rules {
        labeler.rules = serde_json::to_value(r).unwrap_or(serde_json::Value::Array(vec![]));
    }
    labeler.updated_at = chrono::Utc::now();

    let rules_json = labeler.rules.clone();
    sqlx::query_as::<_, Labeler>(
        r#"
        UPDATE labelers SET name = $1, color = $2, auto_apply = $3, enabled = $4, rules = $5, updated_at = $6
        WHERE id = $7 RETURNING *
        "#,
    )
    .bind(labeler.name).bind(labeler.color).bind(labeler.auto_apply).bind(labeler.enabled)
    .bind(rules_json).bind(labeler.updated_at).bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn delete_labeler(
    pool: &DbPool,
    id: &Uuid,
) -> Result<bool, sqlx::Error> {
    let result = sqlx::query("DELETE FROM labelers WHERE id = $1")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(result.rows_affected() > 0)
}

// ============================================================================
// MCP Server queries
// ============================================================================

pub async fn list_mcp_servers(
    pool: &DbPool,
    org_id: Uuid,
) -> Result<Vec<MCPServer>, sqlx::Error> {
    sqlx::query_as::<_, MCPServer>(
        "SELECT * FROM mcp_servers WHERE org_id = $1 ORDER BY created_at DESC"
    )
    .bind(org_id)
    .fetch_all(pool)
    .await
}

pub async fn create_mcp_server(
    pool: &DbPool,
    org_id: Uuid,
    name: &str,
    description: Option<&str>,
    transport: MCPTransport,
    command: Option<&str>,
    args: Option<&[String]>,
    url: Option<&str>,
    env: Option<serde_json::Value>,
    is_enabled: bool,
) -> Result<MCPServer, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, MCPServer>(
        r#"
        INSERT INTO mcp_servers (id, org_id, name, description, transport, command, args, url, env, is_enabled, status, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'disconnected', $11, $11)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(org_id)
    .bind(name)
    .bind(description)
    .bind(transport)
    .bind(command)
    .bind(args)
    .bind(url)
    .bind(env)
    .bind(is_enabled)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn get_mcp_server(
    pool: &DbPool,
    id: &Uuid,
) -> Result<Option<MCPServer>, sqlx::Error> {
    sqlx::query_as::<_, MCPServer>("SELECT * FROM mcp_servers WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn update_mcp_server(
    pool: &DbPool,
    id: &Uuid,
    name: Option<&str>,
    description: Option<&str>,
    transport: Option<MCPTransport>,
    command: Option<&str>,
    args: Option<&[String]>,
    url: Option<&str>,
    env: Option<serde_json::Value>,
    is_enabled: Option<bool>,
) -> Result<Option<MCPServer>, sqlx::Error> {
    let existing = sqlx::query_as::<_, MCPServer>("SELECT * FROM mcp_servers WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut server = match existing {
        Some(s) => s,
        None => return Ok(None),
    };
    if let Some(n) = name { server.name = n.to_string(); }
    if let Some(d) = description { server.description = Some(d.to_string()); }
    if let Some(t) = transport { server.transport = t; }
    if let Some(c) = command { server.command = Some(c.to_string()); }
    if let Some(a) = args { server.args = Some(a.to_vec()); }
    if let Some(u) = url { server.url = Some(u.to_string()); }
    if let Some(e) = env { server.env = Some(e); }
    if let Some(i) = is_enabled { server.is_enabled = i; }
    server.updated_at = chrono::Utc::now();

    sqlx::query_as::<_, MCPServer>(
        r#"
        UPDATE mcp_servers SET name = $1, description = $2, transport = $3, command = $4,
            args = $5, url = $6, env = $7, is_enabled = $8, updated_at = $9
        WHERE id = $10 RETURNING *
        "#,
    )
    .bind(server.name).bind(server.description).bind(server.transport).bind(server.command)
    .bind(server.args).bind(server.url).bind(server.env).bind(server.is_enabled)
    .bind(server.updated_at).bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn delete_mcp_server(
    pool: &DbPool,
    id: &Uuid,
) -> Result<bool, sqlx::Error> {
    let result = sqlx::query("DELETE FROM mcp_servers WHERE id = $1")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(result.rows_affected() > 0)
}

pub async fn toggle_mcp_server(
    pool: &DbPool,
    id: &Uuid,
) -> Result<Option<MCPServer>, sqlx::Error> {
    let existing = sqlx::query_as::<_, MCPServer>("SELECT * FROM mcp_servers WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut server = match existing {
        Some(s) => s,
        None => return Ok(None),
    };
    server.is_enabled = !server.is_enabled;
    server.updated_at = chrono::Utc::now();

    sqlx::query_as::<_, MCPServer>(
        r#"
        UPDATE mcp_servers SET is_enabled = $1, updated_at = $2
        WHERE id = $3 RETURNING *
        "#,
    )
    .bind(server.is_enabled).bind(server.updated_at).bind(id)
    .fetch_optional(pool)
    .await
}

// ============================================================================
// Post Merge Action queries
// ============================================================================

pub async fn list_post_merge_actions(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
) -> Result<Vec<PostMergeAction>, sqlx::Error> {
    match repo_id {
        Some(repo_id) => {
            sqlx::query_as::<_, PostMergeAction>(
                "SELECT * FROM post_merge_actions WHERE org_id = $1 AND repo_id = $2 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .bind(repo_id)
            .fetch_all(pool)
            .await
        }
        None => {
            sqlx::query_as::<_, PostMergeAction>(
                "SELECT * FROM post_merge_actions WHERE org_id = $1 ORDER BY created_at DESC"
            )
            .bind(org_id)
            .fetch_all(pool)
            .await
        }
    }
}

pub async fn create_post_merge_action(
    pool: &DbPool,
    org_id: Uuid,
    repo_id: Option<Uuid>,
    name: &str,
    action_type: PostMergeActionType,
    enabled: bool,
    config: serde_json::Value,
) -> Result<PostMergeAction, sqlx::Error> {
    let id = Uuid::new_v4();
    let now = chrono::Utc::now();
    sqlx::query_as::<_, PostMergeAction>(
        r#"
        INSERT INTO post_merge_actions (id, org_id, repo_id, name, type, enabled, config, created_at, updated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $8)
        RETURNING *
        "#,
    )
    .bind(id)
    .bind(org_id)
    .bind(repo_id)
    .bind(name)
    .bind(action_type)
    .bind(enabled)
    .bind(config)
    .bind(now)
    .fetch_one(pool)
    .await
}

pub async fn get_post_merge_action(
    pool: &DbPool,
    id: &Uuid,
) -> Result<Option<PostMergeAction>, sqlx::Error> {
    sqlx::query_as::<_, PostMergeAction>("SELECT * FROM post_merge_actions WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn update_post_merge_action(
    pool: &DbPool,
    id: &Uuid,
    name: Option<&str>,
    action_type: Option<PostMergeActionType>,
    enabled: Option<bool>,
    config: Option<serde_json::Value>,
) -> Result<Option<PostMergeAction>, sqlx::Error> {
    let existing = sqlx::query_as::<_, PostMergeAction>("SELECT * FROM post_merge_actions WHERE id = $1")
        .bind(id)
        .fetch_optional(pool)
        .await?;

    let mut action = match existing {
        Some(a) => a,
        None => return Ok(None),
    };
    if let Some(n) = name { action.name = n.to_string(); }
    if let Some(t) = action_type { action.r#type = t; }
    if let Some(e) = enabled { action.enabled = e; }
    if let Some(c) = config { action.config = c; }
    action.updated_at = chrono::Utc::now();

    sqlx::query_as::<_, PostMergeAction>(
        r#"
        UPDATE post_merge_actions SET name = $1, type = $2, enabled = $3, config = $4, updated_at = $5
        WHERE id = $6 RETURNING *
        "#,
    )
    .bind(action.name).bind(action.r#type).bind(action.enabled).bind(action.config)
    .bind(action.updated_at).bind(id)
    .fetch_optional(pool)
    .await
}

pub async fn delete_post_merge_action(
    pool: &DbPool,
    id: &Uuid,
) -> Result<bool, sqlx::Error> {
    let result = sqlx::query("DELETE FROM post_merge_actions WHERE id = $1")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(result.rows_affected() > 0)
}
