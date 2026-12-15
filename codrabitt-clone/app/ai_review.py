"""
AI Review Generation Module
Uses Claude API to generate structured code review feedback from findings.
"""

import os
import json
import asyncio
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from fastapi import FastAPI
import httpx
from pydantic import BaseModel, Field


# =============================================================================
# Claude API Configuration
# =============================================================================

CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-20240620")
CLAUDE_API_URL = "https://api.anthropic.com/v1/messages"

# Default headers for Claude API
CLAUDE_HEADERS = {
    "x-api-key": CLAUDE_API_KEY,
    "Content-Type": "application/json",
    "Anthropic-Version": "2023-06-01",
}


# =============================================================================
# Pydantic Models for Claude Response
# =============================================================================


class ClaudeReviewComment(BaseModel):
    """A single review comment from Claude."""
    path: str = Field(..., description="The file path")
    start_line: int = Field(..., description="Starting line number")
    end_line: int = Field(..., description="Ending line number")
    message: str = Field(..., description="Review comment text")
    severity: str = Field(..., description="Severity level: low, medium, high, blocker")
    suggestion: Optional[str] = Field(None, description="Suggested fix")
    confidence: Optional[float] = Field(None, description="Confidence score 0.0-1.0")
    category: Optional[str] = Field(None, description="Issue category: bug, security, performance, style, documentation")
    code_suggestion: Optional[str] = Field(None, description="Actual replacement code snippet")


class ClaudeReviewResult(BaseModel):
    """Structured result from Claude review generation."""
    review_id: str = Field(..., description="Unique review identifier")
    pr_id: str = Field(..., description="Pull request ID")
    repo_id: str = Field(..., description="Repository identifier")
    summary: str = Field(..., description="High-level summary of issues")
    overall_severity: str = Field(..., description="Overall severity: low, medium, high, blocker")
    overall_confidence: Optional[float] = Field(None, description="Overall confidence score 0.0-1.0")
    comments: List[ClaudeReviewComment] = Field(
        default_factory=list,
        description="List of review comments"
    )
    total_issues: int = Field(..., description="Total number of issues found")
    generated_at: datetime = Field(..., description="When the review was generated")


# =============================================================================
# Claude API Client
# =============================================================================


class ClaudeClient:
    """Client for interacting with Claude API to generate code reviews."""

    def __init__(self):
        if not CLAUDE_API_KEY:
            raise ValueError("CLAUDE_API_KEY environment variable not set")
        self.api_key = CLAUDE_API_KEY
        self.model = CLAUDE_MODEL
        self.url = CLAUDE_API_URL

    async def generate_review(
        self,
        findings: List[Dict[str, Any]],
        pr_id: str,
        repo_id: str,
        system_prompt: Optional[str] = None,
    ) -> ClaudeReviewResult:
        """
        Generate a code review from findings using Claude API.

        Args:
            findings: List of finding dicts from CodeMend analysis
            pr_id: Pull request identifier
            repo_id: Repository identifier
            system_prompt: Optional custom system prompt

        Returns:
            ClaudeReviewResult with structured review data
        """
        # Build the user prompt from findings
        user_prompt = self._build_findings_prompt(findings)

        # Build the message payload
        messages = [
            {
                "role": "user",
                "content": user_prompt,
            }
        ]

        # System prompt optional
        system = system_prompt or self._default_system_prompt()

        payload = {
            "model": self.model,
            "max_tokens": 4000,
            "temperature": 0.3,
            "system": system,
            "messages": messages,
        }

        # Make the API call
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.url,
                headers=CLAUDE_HEADERS,
                json=payload,
                timeout=60.0,
            )

            if response.status_code != 200:
                error_detail = f"Claude API error {response.status_code}: {response.text}"
                raise HTTPException(status_code=500, detail=error_detail)

            result = response.json()

        # Parse the Claude response
        return self._parse_clause_response(result)

    async def generate_chat_response(
        self,
        message: str,
        pr_id: str,
        repo_id: str,
        context: Optional[str] = None,
    ) -> str:
        """
        Generate an AI chat response for PR/MR questions.

        Args:
            message: User's chat message
            pr_id: Pull request identifier
            repo_id: Repository identifier
            context: Previous chat history for context

        Returns:
            AI response text
        """
        system_prompt = "You are an expert code reviewer helping with a pull request chat. Answer questions about code changes, findings, and review comments. Reference specific files, line numbers, and findings when relevant. Be concise and helpful."

        user_prompt = (
            'Context (previous chat messages):\n'
            + (context or "No previous messages.")
            + '\n\nCurrent question about PR '
            + pr_id
            + ' in repo '
            + repo_id
            + ':\n'
            + message
            + '\n\nAnswer the user\'s question about this pull request. Be specific and reference code details where relevant.'
        )

        messages = [
            {
                "role": "user",
                "content": user_prompt,
            }
        ]

        payload = {
            "model": self.model,
            "max_tokens": 2000,
            "temperature": 0.3,
            "system": system_prompt,
            "messages": messages,
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.url,
                headers=CLAUDE_HEADERS,
                json=payload,
                timeout=60.0,
            )

            if response.status_code != 200:
                error_detail = f"Claude API error {response.status_code}: {response.text}"
                raise HTTPException(status_code=500, detail=error_detail)

            result = response.json()

        content = result.get("content", [{}])[0].get("text", "")
        return content

    def _default_system_prompt(self) -> str:
        """Default system prompt for code review generation."""
        return """You are an expert code reviewer. Analyze the provided code findings and generate constructive, specific, and actionable code review comments. 

        Your goals:
        - Identify the most critical issues first
        - Provide clear, actionable suggestions for fixes
        - Group related issues together
        - Prioritize by severity
        - Help the developer understand why each issue matters
        - Suggest specific code changes or patterns to fix

        Format your response as valid JSON with the following structure:
        {
            "review_id": "unique-id",
            "pr_id": "pr-number",
            "repo_id": "repo-name",
            "summary": "2-3 sentence overview",
            "overall_severity": "low|medium|high|blocker",
            "overall_confidence": 0.85,
            "comments": [
                {
                    "path": "file/path.js",
                    "start_line": 42,
                    "end_line": 42,
                    "message": "Clear description of the issue",
                    "severity": "low|medium|high|blocker",
                    "suggestion": "Specific code change to fix"
                    "confidence": 0.9,
                    "category": "bug|security|performance|style|documentation",
                    "code_suggestion": "const fixed = value || default;"
                }
            ],
            "total_issues": number
        }"""

    def _build_findings_prompt(self, findings: List[Dict[str, Any]]) -> str:
        """Build a prompt from findings for Claude to generate a review."""
        if not findings:
            return "No findings provided. Generate a summary noting no issues were found."

        # Group findings by category and severity for better organization
        prompt_parts = [
            f"Analyze the following code findings and generate a structured code review:",
            "",
        ]

        # Group by severity for priority ordering
        severity_order = ["blocker", "high", "medium", "low"]
        grouped: Dict[str, List[Dict[str, Any]]] = {s: [] for s in severity_order}

        for f in findings:
            severity = f.get("severity", "medium").lower()
            if severity in grouped:
                grouped[severity].append(f)
            else:
                grouped.setdefault("medium", []).append(f)

        # Build findings description
        for sev in severity_order:
            findings_list = grouped.get(sev, [])
            if not findings_list:
                continue
            prompt_parts.append(f"### {sev.upper()} SEVERITY ISSUES ({len(findings_list)} total)")
            for i, f in enumerate(findings_list, 1):
                path = f.get("path", "unknown")
                title = f.get("title", "unnamed issue")
                description = f.get("description", "")
                start_line = f.get("start_line", 0)
                end_line = f.get("end_line", 0)
                category = f.get("category", "")

                prompt_parts.append(
                    f"{i}. File: {path} (lines {start_line}-{end_line})\n"
                    f"   Title: {title}\n"
                    f"   Description: {description}\n"
                    f"   Category: {category}\n"
                    f"   Lines: {start_line}-{end_line}"
                )
            prompt_parts.append("")

        # Add closing instructions
        prompt_parts.extend([
            "Generate a structured JSON code review with:",
            "- A 2-3 sentence summary of the overall issues",
            "- overall_severity: the most critical severity level present",
            "- overall_confidence: your confidence score 0.0-1.0 in the overall review",
            "- comments array with one entry per issue, each containing:",
            "  * path: the file path",
            "  * start_line and end_line: the affected line range",
            "  * message: a clear, concise description of the issue",
            "  * severity: low|medium|high|blocker matching the finding's severity",
            "  * suggestion: a specific, actionable code fix suggestion (or null if none)",
            "  * confidence: your confidence score 0.0-1.0 for this comment",
            "  * category: bug|security|performance|style|documentation",
            "  * code_suggestion: actual replacement code snippet (or null if none)",
            "- total_issues: the total count of issues reviewed",
            "- review_id: a unique identifier (use uuid format)",
            "- pr_id: pass through the PR identifier",
            "- repo_id: pass through the repository identifier",
            "",
            "IMPORTANT: Return ONLY the JSON object, no surrounding text or explanations.",
        ])

        return "\n".join(prompt_parts)

    def _parse_clause_response(self, claude_result: dict) -> ClaudeReviewResult:
        """Parse the Claude API response into our model."""
        content = claude_result.get("content", [{}])[0].get("text", "{}")

        try:
            # Extract JSON from the response
            json_start = content.find("{")
            json_end = content.rfind("}") + 1
            if json_start >= 0 and json_end > json_start:
                json_str = content[json_start:json_end]
                data = json.loads(json_str)
            else:
                data = json.loads(content)
        except (json.JSONDecodeError, IndexError) as e:
            # Fallback: create a minimal review from available data
            data = {
                "review_id": f"review-{datetime.utcnow().timestamp()}",
                "pr_id": "unknown",
                "repo_id": "unknown",
                "summary": "Failed to parse Claude response, generated fallback review",
                "overall_severity": "medium",
                "comments": [],
                "total_issues": 0,
            }

        # Build ClaudeReviewComment objects
        comments = []
        for comment_data in data.get("comments", []):
            comment = ClaudeReviewComment(
                path=comment_data.get("path", ""),
                start_line=comment_data.get("start_line", 0),
                end_line=comment_data.get("end_line", 0),
                message=comment_data.get("message", ""),
                severity=comment_data.get("severity", "medium"),
                suggestion=comment_data.get("suggestion"),
                confidence=comment_data.get("confidence"),
                category=comment_data.get("category"),
                code_suggestion=comment_data.get("code_suggestion"),
            )
            comments.append(comment)

        # Build the result
        result = ClaudeReviewResult(
            review_id=data.get("review_id", f"review-{datetime.utcnow().timestamp()}"),
            pr_id=data.get("pr_id", ""),
            repo_id=data.get("repo_id", ""),
            summary=data.get("summary", "No summary available"),
            overall_severity=data.get("overall_severity", "medium"),
            overall_confidence=data.get("overall_confidence"),
            comments=comments,
            total_issues=data.get("total_issues", len(comments)),
            generated_at=datetime.now(timezone.utc),
        )

        return result


# =============================================================================
# FastAPI Dependencies
# =============================================================================


claude_client: Optional[ClaudeClient] = None


def get_claude_client() -> ClaudeClient:
    """Get or create Claude client instance."""
    global claude_client
    if claude_client is None:
        claude_client = ClaudeClient()
    return claude_client


def get_claude_client_safe() -> Optional[ClaudeClient]:
    """Get Claude client if API key is configured, else None."""
    if not CLAUDE_API_KEY:
        return None
    try:
        return get_claude_client()
    except ValueError:
        return None


# =============================================================================
# Review Generation Function
# =============================================================================


async def generate_ai_review(
    findings: List[Dict[str, Any]],
    pr_id: str,
    repo_id: str,
    system_prompt: Optional[str] = None,
) -> ClaudeReviewResult:
    """
    Generate an AI review from findings.

    This is the core function that connects CodeMend findings to AI-generated
    code review comments.
    """
    client = get_claude_client_safe()

    # If no API key configured, return a fallback review
    if client is None:
        return ClaudeReviewResult(
            review_id=f"review-{datetime.utcnow().timestamp()}",
            pr_id=pr_id,
            repo_id=repo_id,
            summary="AI review generation not configured - CLAUDE_API_KEY not set. Set the environment variable to enable AI reviews.",
            overall_severity="medium",
            comments=[],
            total_issues=0,
            generated_at=datetime.now(timezone.utc),
        )

    return await client.generate_review(
        findings=findings,
        pr_id=pr_id,
        repo_id=repo_id,
        system_prompt=system_prompt,
    )


# =============================================================================
# FastAPI Endpoints (will be added to main.py)
# =============================================================================


async def register_ai_review_endpoints(app: FastAPI):
    """
    Register AI review generation endpoints on the FastAPI app.

    Adds:
    - POST /api/v1/reviews/generate - Generate AI review from findings
    - GET /api/v1/reviews/health - Health check for AI service
    """

    from .ai_review import get_claude_client_safe, generate_ai_review, ClaudeReviewResult

    @app.post(
        "/api/v1/reviews/generate",
        response_model=ClaudeReviewResult,
        summary="Generate AI code review from findings",
    )
    async def generate_review_endpoint(
        request: Request,
        findings: List[Dict[str, Any]],
        pr_id: str = Body(...),
        repo_id: str = Body(...),
        system_prompt: Optional[str] = Body(None, description="Optional custom system prompt"),
        db = Depends(get_db),
        auth = Depends(get_auth),
    ):
        """
        Generate an AI-powered code review from code findings.

        Takes CodeMend analysis findings and uses Claude API to generate
        structured review comments with severity, locations, and suggestions.

        **Authentication**: Bearer JWT or X-API-Key required.

        **Request body**:
        - findings: List of finding objects from CodeMend analysis
        - pr_id: Pull request identifier
        - repo_id: Repository identifier
        - system_prompt: Optional custom system prompt for Claude

        **Response**:
        - review_id: Unique review identifier
        - summary: High-level summary of issues
        - overall_severity: Overall severity level
        - comments: List of review comments with path, line numbers, messages, severity, and suggestions
        - total_issues: Total number of issues reviewed
        - generated_at: When the review was generated
        """
        # Auth check - already validated by dependency
        auth_result = auth  # Already validated by dependency

        # Generate the AI review
        review_result = await generate_ai_review(
            findings=findings,
            pr_id=pr_id,
            repo_id=repo_id,
            system_prompt=system_prompt,
        )

        # Store the review metadata (could be extended to persist to DB)
        # For now, just return the review result

        return review_result

    @app.get(
        "/api/v1/reviews/health",
        response_model=dict,
        summary="AI service health check",
    )
    async def ai_health_check():
        """Check if the AI review service is operational."""
        # Check if Claude API key is configured
        client = get_claude_client_safe()

        if client is None:
            return {
                "status": "configured_missing",
                "message": "CLAUDE_API_KEY not set. Set the environment variable to enable AI reviews.",
                "model": None,
                "api_key_configured": False,
            }

        # API key is configured - service is ready
        return {
            "status": "healthy",
            "message": "AI review service is configured and ready",
            "model": client.model,
            "api_key_configured": True,
        }

    @app.post(
        "/api/v1/reviews/batch",
        response_model=List[ClaudeReviewResult],
        summary="Batch generate AI reviews from multiple PRs",
    )
    async def batch_generate_reviews(
        requests: List[dict],
        db = Depends(get_db),
        auth = Depends(get_auth),
    ):
        """
        Batch generate AI reviews for multiple PRs.

        **Request body**: List of objects, each containing:
        - findings: List of finding objects
        - pr_id: Pull request identifier
        - repo_id: Repository identifier

        **Response**: List of ClaudeReviewResult objects
        """
        client = get_claude_client_safe()
        results = []

        for req in requests:
            findings = req.get("findings", [])
            pr_id = req.get("pr_id", "")
            repo_id = req.get("repo_id", "")

            review_result = await generate_ai_review(
                findings=findings,
                pr_id=pr_id,
                repo_id=repo_id,
            )
            results.append(review_result)

        return results
