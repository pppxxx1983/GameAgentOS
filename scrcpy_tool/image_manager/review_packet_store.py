"""
Review packet store for stable segment processing.

A review packet is the handoff unit between automatic stable-segment detection
and slower reviewers such as a human annotator or a VLM teacher.  The store is
intentionally single-flight: while one packet is pending or in review, new
stable segments are not persisted as new packets.
"""

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .image_codec import ImageCodec, SaveOptions, ImageFormat


@dataclass
class ReviewPacket:
    packet_id: str
    segment_id: str
    status: str
    created_at: float
    updated_at: float
    packet_dir: str
    manifest_file: str
    representative_image: str
    segment: Dict
    notes: List[Dict] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "packet_id": self.packet_id,
            "segment_id": self.segment_id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "packet_dir": self.packet_dir,
            "manifest_file": self.manifest_file,
            "representative_image": self.representative_image,
            "segment": self.segment,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "ReviewPacket":
        return cls(
            packet_id=data["packet_id"],
            segment_id=data["segment_id"],
            status=data["status"],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            packet_dir=data["packet_dir"],
            manifest_file=data["manifest_file"],
            representative_image=data["representative_image"],
            segment=data["segment"],
            notes=data.get("notes", []),
        )


class ReviewPacketStore:
    """Persist and gate stable-segment review packets."""

    STATUS_PENDING = "pending"
    STATUS_IN_REVIEW = "in_review"
    STATUS_COMPLETED = "completed"
    STATUS_REJECTED = "rejected"
    OPEN_STATUSES = {STATUS_PENDING, STATUS_IN_REVIEW}

    INDEX_FILE = "index.json"

    def __init__(self, packets_dir: Path):
        self.packets_dir = Path(packets_dir)
        self.pending_dir = self.packets_dir / self.STATUS_PENDING
        self.in_review_dir = self.packets_dir / self.STATUS_IN_REVIEW
        self.completed_dir = self.packets_dir / self.STATUS_COMPLETED
        self.rejected_dir = self.packets_dir / self.STATUS_REJECTED
        for path in (
            self.pending_dir,
            self.in_review_dir,
            self.completed_dir,
            self.rejected_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

        self._index: Dict[str, Dict] = {}
        self._load_index()

    def has_open_packet(self) -> bool:
        return self.get_open_packet() is not None

    def get_open_packet(self) -> Optional[ReviewPacket]:
        for info in self._index.values():
            if info.get("status") in self.OPEN_STATUSES:
                return ReviewPacket.from_dict(info)
        return None

    def create_from_segment(
        self,
        segment,
        representative_frame: np.ndarray,
        source: str = "stable_segment",
        extra_meta: Optional[Dict] = None,
    ) -> Optional[ReviewPacket]:
        """
        Create a packet for a closed stable segment.

        Returns None when another packet is still pending or in review.
        """
        if self.has_open_packet():
            return None

        now = time.time()
        packet_id = f"pkt_{uuid.uuid4().hex[:8]}_{int(now)}"
        packet_dir = self.pending_dir / packet_id
        packet_dir.mkdir(parents=True, exist_ok=False)

        image_path = packet_dir / "representative.jpg"
        ImageCodec.save(
            image_path,
            representative_frame,
            SaveOptions(format=ImageFormat.JPG, quality=92),
        )

        segment_dict = segment.to_dict() if hasattr(segment, "to_dict") else dict(segment)
        if extra_meta:
            segment_dict.update(extra_meta)
        manifest_path = packet_dir / "manifest.json"
        packet = ReviewPacket(
            packet_id=packet_id,
            segment_id=segment_dict["segment_id"],
            status=self.STATUS_PENDING,
            created_at=now,
            updated_at=now,
            packet_dir=str(packet_dir.relative_to(self.packets_dir)),
            manifest_file=str(manifest_path.relative_to(self.packets_dir)),
            representative_image=str(image_path.relative_to(self.packets_dir)),
            segment=segment_dict,
            notes=[{
                "time": now,
                "source": source,
                "event": "created",
                **(extra_meta or {}),
            }],
        )
        self._write_packet(packet)
        self._index[packet.packet_id] = packet.to_dict()
        self._save_index()
        return packet

    def start_review(self, packet_id: str, reviewer: str = "human") -> ReviewPacket:
        return self._transition(packet_id, self.STATUS_IN_REVIEW, reviewer, "start_review")

    def complete(self, packet_id: str, reviewer: str, result: Dict) -> ReviewPacket:
        return self._transition(packet_id, self.STATUS_COMPLETED, reviewer, "complete", result)

    def reject(self, packet_id: str, reviewer: str, reason: str) -> ReviewPacket:
        return self._transition(
            packet_id,
            self.STATUS_REJECTED,
            reviewer,
            "reject",
            {"reason": reason},
        )

    def list_packets(self, status: Optional[str] = None) -> List[ReviewPacket]:
        packets = []
        for info in self._index.values():
            if status is None or info.get("status") == status:
                packets.append(ReviewPacket.from_dict(info))
        return sorted(packets, key=lambda p: p.created_at)

    def _transition(
        self,
        packet_id: str,
        status: str,
        reviewer: str,
        event: str,
        payload: Optional[Dict] = None,
    ) -> ReviewPacket:
        info = self._index.get(packet_id)
        if info is None:
            raise KeyError(f"Review packet not found: {packet_id}")

        packet = ReviewPacket.from_dict(info)
        old_abs_dir = self.packets_dir / packet.packet_dir
        target_base = self._dir_for_status(status)
        new_abs_dir = target_base / packet.packet_id
        if old_abs_dir.resolve() != new_abs_dir.resolve():
            old_abs_dir.rename(new_abs_dir)

        now = time.time()
        packet.status = status
        packet.updated_at = now
        packet.packet_dir = str(new_abs_dir.relative_to(self.packets_dir))
        packet.manifest_file = str((new_abs_dir / "manifest.json").relative_to(self.packets_dir))
        packet.representative_image = str((new_abs_dir / "representative.jpg").relative_to(self.packets_dir))
        note = {
            "time": now,
            "reviewer": reviewer,
            "event": event,
        }
        if payload:
            note.update(payload)
        packet.notes.append(note)

        self._write_packet(packet)
        self._index[packet.packet_id] = packet.to_dict()
        self._save_index()
        return packet

    def _dir_for_status(self, status: str) -> Path:
        if status == self.STATUS_PENDING:
            return self.pending_dir
        if status == self.STATUS_IN_REVIEW:
            return self.in_review_dir
        if status == self.STATUS_COMPLETED:
            return self.completed_dir
        if status == self.STATUS_REJECTED:
            return self.rejected_dir
        raise ValueError(f"Unknown packet status: {status}")

    def _write_packet(self, packet: ReviewPacket):
        manifest_path = self.packets_dir / packet.manifest_file
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(packet.to_dict(), f, ensure_ascii=False, indent=2)

    def _load_index(self):
        index_path = self.packets_dir / self.INDEX_FILE
        if not index_path.exists():
            self._index = {}
            return
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                self._index = json.load(f)
        except Exception:
            self._index = {}

    def _save_index(self):
        index_path = self.packets_dir / self.INDEX_FILE
        with open(index_path, "w", encoding="utf-8") as f:
            json.dump(self._index, f, ensure_ascii=False, indent=2)
