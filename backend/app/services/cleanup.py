"""Rows that point at clips/projects and must go before them (SQLite
enforces the foreign keys).  YouTube package *folders* on disk are left in
place: they are finished deliverables the user may still want."""

from typing import List

from app.database import AssistantMessage, AssistantSession, ClipRevision, YouTubePackage


def remove_clip_links(db, clip_ids: List[int]) -> None:
    if not clip_ids:
        return
    db.query(ClipRevision).filter(ClipRevision.clip_id.in_(clip_ids)).delete(synchronize_session=False)
    db.query(YouTubePackage).filter(YouTubePackage.clip_id.in_(clip_ids)).delete(synchronize_session=False)


def remove_project_sessions(db, project_id: int) -> None:
    sids = [s.id for s in db.query(AssistantSession.id).filter(AssistantSession.project_id == project_id)]
    if sids:
        db.query(AssistantMessage).filter(AssistantMessage.session_id.in_(sids)).delete(synchronize_session=False)
        db.query(AssistantSession).filter(AssistantSession.id.in_(sids)).delete(synchronize_session=False)


def package_running(db, clip_ids: List[int]) -> bool:
    return bool(clip_ids) and db.query(YouTubePackage.id).filter(
        YouTubePackage.clip_id.in_(clip_ids), YouTubePackage.status.in_(("pending", "processing"))).first() is not None
