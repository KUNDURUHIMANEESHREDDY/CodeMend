codrabitt-sdk: Python client SDK for the CodeRabbit API Clone (codrabitt-clone)

API client (CodrabittClient) with async/await, authentication support (API key login + JWT refresh),
typed dataclass responses, pagination/filtering, and full coverage of all 33 REST endpoints:

  Auth: login, refresh, list/create/delete API keys (admin)
  Repos: list repos, get/create/update repo config
  Findings: list/get/create/update/delete findings
  Triage: list triage items, update triage column
  Verification runs: list/start/get/finish verification runs
  Reviews: list reviews, generate AI review, batch reviews, AI health, get review
  Comments: post GitHub/GitLab comments
  Analytics: overview, trends
  Chat: about PR, chat history
  Webhook secrets: list/create/delete
  Webhooks: GitHub/GitLab webhook ingestion
  OAuth: authorize/callback (GitHub, GitLab), get stored token
