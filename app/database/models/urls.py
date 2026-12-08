from datetime import datetime
from sqlalchemy import Column, DateTime, String, UUID

from app.database import Base


class URL(Base):
    __tablename__ = "urls"

    code = Column(String, primary_key=True)
    redirect_url = Column(String, nullable=False)
    page_id = Column(UUID(as_uuid=True), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now
    )
