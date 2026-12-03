import base64
from typing import Any

import httpx


class GitHubPRClient:
    """Async GitHub REST v3 PR creator scoped to one configured repository."""

    def __init__(self, *, token: str, repo: str, timeout_s: float = 15.0) -> None:
        self.token = token.strip()
        self.repo = repo.strip()
        self.timeout_s = timeout_s

    def is_configured(self) -> bool:
        return bool(self.token and self.repo and "/" in self.repo)

    async def open_heal_pr(
        self,
        *,
        branch: str,
        title: str,
        body: str,
        files: dict[str, str],
        base_branch: str = "main",
    ) -> str:
        if not self.is_configured():
            raise RuntimeError("GITHUB_TOKEN or GITHUB_REPO is not configured")

        api = f"https://api.github.com/repos/{self.repo}"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        async with httpx.AsyncClient(timeout=self.timeout_s, headers=headers) as client:
            # 1. Get base branch SHA
            ref_resp = await client.get(f"{api}/git/ref/heads/{base_branch}")
            ref_resp.raise_for_status()
            base_sha = ref_resp.json()["object"]["sha"]

            # 2. Create deterministic branch (ignore 422 if branch already exists from retry)
            br_resp = await client.post(
                f"{api}/git/refs",
                json={"ref": f"refs/heads/{branch}", "sha": base_sha},
            )
            if br_resp.status_code not in {201, 422}:
                br_resp.raise_for_status()

            # 3. Upsert each file on branch
            for path, content in files.items():
                existing = await client.get(f"{api}/contents/{path}", params={"ref": branch})
                sha = existing.json().get("sha") if existing.status_code == 200 else None
                put_body: dict[str, Any] = {
                    "message": f"chore(driftgate): update {path}",
                    "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                    "branch": branch,
                }
                if sha:
                    put_body["sha"] = sha
                put_resp = await client.put(f"{api}/contents/{path}", json=put_body)
                put_resp.raise_for_status()

            # 4. Check for existing open PR on branch or create one
            pulls = await client.get(
                f"{api}/pulls",
                params={"head": f"{self.repo.split('/')[0]}:{branch}", "state": "open"},
            )
            pulls.raise_for_status()
            existing_pulls = pulls.json()
            if existing_pulls:
                return str(existing_pulls[0]["html_url"])

            pr_resp = await client.post(
                f"{api}/pulls",
                json={"title": title, "body": body, "head": branch, "base": base_branch},
            )
            pr_resp.raise_for_status()
            return str(pr_resp.json()["html_url"])
