from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import passwords
from app.db.users import UserRecord, find_user
from app.schemas.api import Credentials, User


def register_user(session: Session, credentials: Credentials) -> User | None:
    record = UserRecord(
        username=credentials.username,
        password_hash=passwords.hash(credentials.password.get_secret_value()),
    )
    session.add(record)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if find_user(session, credentials.username) is not None:
            return None
        raise
    return User(user_id=record.id, username=record.username)


def authenticate(session: Session, credentials: Credentials) -> User | None:
    record = find_user(session, credentials.username)
    password = credentials.password.get_secret_value()
    if record is None:
        # Сохраняем стоимость проверки пароля и для неизвестного имени.
        passwords.hash(password)
        return None
    if not passwords.verify(password, record.password_hash):
        return None
    return User(user_id=record.id, username=record.username)
