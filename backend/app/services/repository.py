import logging
import tempfile
from base64 import b64encode
from collections import OrderedDict, defaultdict
from threading import RLock
from time import monotonic

from fastapi import HTTPException
from git import Repo
from git.exc import GitCommandError

from app.core.config import get_settings
from app.schemas.review import RepositorySnapshot
from app.utils.github import parse_github_url

logger = logging.getLogger(__name__)

SKIPPED = {"node_modules", ".git", "dist", "build", ".next", "vendor", "coverage"}
TEXT_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".rb", ".php",
    ".cs", ".rs", ".vue", ".html", ".css", ".sql", ".yml", ".yaml",
    ".json", ".md",
}
LANGUAGE_BY_EXTENSION = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript",
    ".tsx": "TypeScript", ".go": "Go", ".java": "Java", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".rs": "Rust", ".vue": "Vue", ".html": "HTML",
    ".css": "CSS", ".sql": "SQL", ".yml": "YAML", ".yaml": "YAML",
}
SNAPSHOT_CACHE_SECONDS = 120
SNAPSHOT_CACHE_MAX_BYTES = 1_000_000
SNAPSHOT_CACHE_MAX_ENTRIES = 8
_SNAPSHOT_CACHE: OrderedDict[str, tuple[float, RepositorySnapshot, dict[str, str]]] = OrderedDict()
_SNAPSHOT_CACHE_LOCK = RLock()


def _get_cached_snapshot(key: str) -> tuple[RepositorySnapshot, dict[str, str]] | None:
    with _SNAPSHOT_CACHE_LOCK:
        entry = _SNAPSHOT_CACHE.get(key)
        if not entry:
            return None
        expires_at, snapshot, source = entry
        if expires_at <= monotonic():
            del _SNAPSHOT_CACHE[key]
            return None
        _SNAPSHOT_CACHE.move_to_end(key)
        return snapshot.model_copy(deep=True), source.copy()


def _cache_snapshot(key: str, snapshot: RepositorySnapshot, source: dict[str, str]) -> None:
    content_bytes = sum(len(contents.encode("utf-8", errors="replace")) for contents in source.values())
    if content_bytes > SNAPSHOT_CACHE_MAX_BYTES:
        return
    with _SNAPSHOT_CACHE_LOCK:
        _SNAPSHOT_CACHE[key] = (monotonic() + SNAPSHOT_CACHE_SECONDS, snapshot.model_copy(deep=True), source.copy())
        _SNAPSHOT_CACHE.move_to_end(key)
        while len(_SNAPSHOT_CACHE) > SNAPSHOT_CACHE_MAX_ENTRIES:
            _SNAPSHOT_CACHE.popitem(last=False)


class RepositoryService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def snapshot(self, url: str) -> tuple[RepositorySnapshot, dict[str, str]]:
        owner, repo_name = parse_github_url(url)
        clone_url = f"https://github.com/{owner}/{repo_name}.git"
        cached = _get_cached_snapshot(clone_url)
        if cached:
            return cached
        git_env = {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "http.lowSpeedLimit",
            "GIT_CONFIG_VALUE_0": "1000",
            "GIT_CONFIG_KEY_1": "http.lowSpeedTime",
            "GIT_CONFIG_VALUE_1": "20",
        }
        anonymous_git_env = git_env.copy()
        github_token = (self.settings.github_token or "").strip()
        if github_token:
            credentials = b64encode(f"x-access-token:{github_token}".encode()).decode("ascii")
            git_env.update({
                "GIT_CONFIG_COUNT": "3",
                "GIT_CONFIG_KEY_2": "http.https://github.com/.extraheader",
                "GIT_CONFIG_VALUE_2": f"AUTHORIZATION: basic {credentials}",
            })

        try:
            with tempfile.TemporaryDirectory(prefix="codemedic-repository-") as directory:
                def clone(env):
                    return Repo.clone_from(
                        clone_url,
                        directory,
                        depth=1,
                        # Fetch only blobs this scanner can inspect. With blob:none,
                        # Git lazily fetched each text file separately, adding a
                        # network round trip per file (about 13 seconds locally).
                        filter=f"blob:limit={self.settings.max_file_bytes}",
                        no_checkout=True,
                        env=env,
                    )

                try:
                    repo = clone(git_env)
                except GitCommandError as exc:
                    details = str(exc.stderr or exc).lower()
                    if not github_token or not any(term in details for term in ("authentication failed", "invalid username or token", "401")):
                        raise
                    # A stale token should not prevent access to a public repo.
                    logger.info("GitHub token was rejected; retrying public repository read without authentication")
                    repo = clone(anonymous_git_env)
                try:
                    commit = repo.head.commit
                    default_branch = repo.active_branch.name
                    paths: list[str] = []
                    source: dict[str, str] = {}
                    tree: dict[str, list[str]] = defaultdict(list)
                    languages: set[str] = set()

                    for item in commit.tree.traverse():
                        if item.type != "blob" or any(part in SKIPPED for part in item.path.split("/")):
                            continue
                        if len(paths) >= self.settings.max_repository_files:
                            break

                        path = item.path
                        paths.append(path)
                        parent = path.split("/")[0] if "/" in path else "root"
                        tree[parent].append(path)
                        ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
                        if ext in LANGUAGE_BY_EXTENSION:
                            languages.add(LANGUAGE_BY_EXTENSION[ext])
                        if ext in TEXT_EXTENSIONS and item.size <= self.settings.max_file_bytes:
                            try:
                                source[path] = item.data_stream.read().decode("utf-8", errors="replace")
                            except Exception as exc:
                                logger.info("Skipping unreadable repository file %s: %s", path, exc)

                    snapshot = RepositorySnapshot(
                        name=f"{owner}/{repo_name}",
                        url=url,
                        default_branch=default_branch,
                        commit_sha=commit.hexsha,
                        file_count=len(paths),
                        languages=sorted(languages),
                        files=paths,
                        tree=dict(tree),
                    )
                    _cache_snapshot(clone_url, snapshot, source)
                    return snapshot, source
                finally:
                    # Windows cannot remove the temporary clone while GitPython
                    # still holds its repository handle open.
                    repo.close()
        except GitCommandError as exc:
            details = str(exc.stderr or exc)
            logger.warning("Unable to clone public repository %s: %s", url, details)
            lowered = details.lower()
            if "not found" in lowered or "authentication failed" in lowered or "could not read username" in lowered:
                raise HTTPException(404, "Repository could not be cloned. Confirm it is public and the URL is correct.") from exc
            raise HTTPException(502, "GitHub could not be reached while reading the repository. Please try again.") from exc
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Unable to inspect repository %s", url)
            raise HTTPException(502, "Repository inspection failed. Please try again.") from exc
