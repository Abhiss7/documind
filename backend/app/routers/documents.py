import os

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Document, User
from app.schemas import DocumentOut
from app.security import get_current_user
from app.services.chunking import SUPPORTED_EXTENSIONS
from app.services.ingestion import process_document

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _owned_document(db: Session, user: User, document_id: int) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Document:
    filename = os.path.basename(file.filename or "upload")
    if os.path.splitext(filename)[1].lower() not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF, TXT and MD files are supported"
        )

    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File is too large")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is empty")

    doc = Document(owner_id=user.id, filename=filename, status="processing")
    db.add(doc)
    db.commit()
    background.add_task(process_document, doc.id, filename, data)
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Document]:
    return list(
        db.scalars(
            select(Document).where(Document.owner_id == user.id).order_by(Document.id.desc())
        )
    )


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Document:
    return _owned_document(db, user, document_id)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    db.delete(_owned_document(db, user, document_id))
    db.commit()
