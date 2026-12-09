from collections.abc import Iterator
from app.schemas.review import ProgressEvent, RepositorySnapshot, ReviewResponse
from app.services.gemini_service import GeminiReviewService
from app.services.scanner import scan

class ReviewOrchestrator:
    stages = [("analyze", "Analyzing repository structure"), ("summary", "Creating architecture summary"), ("bugs", "Detecting bugs and code smells"), ("security", "Reviewing security posture"), ("readme", "Generating documentation"), ("tests", "Generating test strategy"), ("improve", "Prioritizing improvements")]
    def __init__(self) -> None: self.ai = GeminiReviewService()

    def run(self, snapshot: RepositorySnapshot, source: dict[str, str]) -> Iterator[ProgressEvent]:
        for stage, message in self.stages:
            yield ProgressEvent(step=stage, status="running", message=f"Queued for the single repository review: {message}")

        findings = scan(source)
        reports = self.ai.review_all(snapshot, source, findings)
        for stage, message in self.stages:
            report = reports[stage]
            yield ProgressEvent(step=stage, status="completed", message=f"{stage.title()} complete", data=report)
