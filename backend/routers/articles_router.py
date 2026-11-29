"""
articles_router.py

API công khai cho mục "Tin tức & trải nghiệm".
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.database import get_db

router = APIRouter(prefix="/api/articles", tags=["Articles"])


@router.get(
    "",
    response_model=list[schemas.ArticleResponse],
    status_code=status.HTTP_200_OK,
)
def list_articles(
    category: Optional[str] = Query(None, description="Lọc theo chuyên mục"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[models.Article]:
    """Danh sách bài viết mới nhất, có lọc chuyên mục và giới hạn số lượng."""

    query = db.query(models.Article)
    if category:
        query = query.filter(models.Article.category == category.strip().upper())

    return (
        query.order_by(models.Article.created_at.desc(), models.Article.id.desc())
        .limit(limit)
        .all()
    )


@router.get(
    "/{article_id}",
    response_model=schemas.ArticleResponse,
    status_code=status.HTTP_200_OK,
)
def get_article(
    article_id: int,
    db: Session = Depends(get_db),
) -> models.Article:
    """Chi tiết một bài viết."""

    article = (
        db.query(models.Article).filter(models.Article.id == article_id).first()
    )
    if article is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài viết.",
        )
    return article
