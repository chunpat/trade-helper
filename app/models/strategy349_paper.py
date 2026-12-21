"""仅保存公开行情推演的 349 实验，不关联任何用户交易账户。"""

from sqlalchemy import JSON, BigInteger, Boolean, Column, Integer, String, UniqueConstraint

from app.models.base import Base


class Paper349State(Base):
    __tablename__ = "strategy349_paper_state"
    id = Column(Integer, primary_key=True)
    minute = Column(BigInteger, nullable=False)
    snapshot = Column(JSON, nullable=False)


class Paper349Order(Base):
    __tablename__ = "strategy349_paper_orders"
    __table_args__ = (UniqueConstraint("symbol", "confirmed_at", name="uq_paper349_signal"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(64), nullable=False)
    confirmed_at = Column(BigInteger, nullable=False)
    status = Column(String(20), nullable=False, index=True)
    detail = Column(JSON, nullable=False)


class Paper349Run(Base):
    """按用户隔离。旧版共享盘在原表中保留。"""

    __tablename__ = "strategy349_paper_runs"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=False, index=True)
    status = Column(String(16), nullable=False)
    config = Column(JSON, nullable=False)
    changed_at = Column(BigInteger, nullable=False)
    minute = Column(BigInteger, nullable=False)
    snapshot = Column(JSON, nullable=False)


class Paper349Trade(Base):
    __tablename__ = "strategy349_paper_trades"
    __table_args__ = (UniqueConstraint("run_id", "symbol", "confirmed_at", name="uq_paper349_run_signal"),)
    id = Column(Integer, primary_key=True)
    run_id = Column(Integer, nullable=False, index=True)
    symbol = Column(String(64), nullable=False)
    confirmed_at = Column(BigInteger, nullable=False)
    status = Column(String(20), nullable=False, index=True)
    detail = Column(JSON, nullable=False)


class Paper349Point(Base):
    """按模拟盘保存收益变化，同一分钟只允许记账一次。"""

    __tablename__ = "strategy349_paper_points"
    run_id = Column(Integer, primary_key=True, autoincrement=False)
    minute = Column(BigInteger, primary_key=True, autoincrement=False)
    amounts = Column(JSON, nullable=False)
    boundary = Column(Boolean, nullable=False, default=False)
