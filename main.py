from fastapi import FastAPI, Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy import create_engine, Column, Integer, String, ForeignKey, DateTime, Boolean, func, or_
from sqlalchemy.orm import sessionmaker, declarative_base, relationship, Session
from pydantic import BaseModel, EmailStr
from pydantic_settings import BaseSettings
from passlib.context import CryptContext
from jose import jwt, JWTError
from typing import Optional
from datetime import datetime, timedelta, timezone
import enum

class Settings(BaseSettings):
    SECRET_KEY: str = "CHANGE_THIS_SECRET_KEY"
    DATABASE_URL: str = "sqlite:///./clinic.db"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    class Config:
        env_file = ".env"


settings = Settings()


engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

app = FastAPI(title="Clinic API with Auth")


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

ALGORITHM = "HS256"

class UserRole(str, enum.Enum):
    user = "user"
    admin = "admin"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    role = Column(String, default=UserRole.user.value, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Doctor(Base):
    __tablename__ = "doctors"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)

    appointments = relationship("Appointment", back_populates="doctor", cascade="all, delete-orphan")


class Patient(Base):
    __tablename__ = "patients"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String, nullable=False)
    last_name = Column(String, nullable=False)
    phone = Column(String, default="")

    appointments = relationship("Appointment", back_populates="patient", cascade="all, delete-orphan")


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True, index=True)
    doctor_id = Column(Integer, ForeignKey("doctors.id"), nullable=False)
    patient_id = Column(Integer, ForeignKey("patients.id"), nullable=False)
    date = Column(DateTime, default=datetime.utcnow)

    doctor = relationship("Doctor", back_populates="appointments")
    patient = relationship("Patient", back_populates="appointments")

class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    email: EmailStr
    role: str
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DoctorCreate(BaseModel):
    first_name: str
    last_name: str


class DoctorUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class DoctorOut(BaseModel):
    id: int
    first_name: str
    last_name: str

    class Config:
        from_attributes = True


class PatientCreate(BaseModel):
    first_name: str
    last_name: str
    phone: Optional[str] = ""


class PatientUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None


class PatientOut(BaseModel):
    id: int
    first_name: str
    last_name: str
    phone: str

    class Config:
        from_attributes = True


class AppointmentCreate(BaseModel):
    doctor_id: int
    patient_id: int
    date: Optional[datetime] = None


class AppointmentUpdate(BaseModel):
    doctor_id: Optional[int] = None
    patient_id: Optional[int] = None
    date: Optional[datetime] = None


class AppointmentOut(BaseModel):
    id: int
    date: datetime
    doctor: DoctorOut
    patient: PatientOut

    class Config:
        from_attributes = True


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()

    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    to_encode.update({"exp": expire})

    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)


def verify_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])

        username = payload.get("sub")
        exp = payload.get("exp")

        if username is None or exp is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token"
            )

        return payload

    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials"
        )


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    payload = verify_access_token(token)
    username = payload.get("sub")

    user = db.query(User).filter(User.username == username).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user"
        )

    return user


def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.admin.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )

    return current_user


def paginate(query, page: int, per_page: int):
    total = query.count()
    items = query.offset((page - 1) * per_page).limit(per_page).all()

    return {
        "data": items,
        "meta": {
            "page": page,
            "per_page": per_page,
            "total": total,
            "pages": (total + per_page - 1) // per_page
        }
    }


def check_doctor_exists(db: Session, doctor_id: int):
    doctor = db.get(Doctor, doctor_id)

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    return doctor


def check_patient_exists(db: Session, patient_id: int):
    patient = db.get(Patient, patient_id)

    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    return patient


@app.post("/auth/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register_user(payload: UserCreate, db: Session = Depends(get_db)):
    existing_user = db.query(User).filter(
        or_(
            User.username == payload.username,
            User.email == payload.email
        )
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already exists"
        )

    user = User(
        username=payload.username,
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
        role=UserRole.user.value,
        is_active=True
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


@app.post("/auth/login", response_model=Token)
def login_user(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.username == form_data.username).first()

    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user"
        )

    access_token = create_access_token(data={"sub": user.username})

    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


@app.get("/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user



@app.get("/api/doctors", response_model=dict)
def get_doctors(
    page: int = Query(1, ge=1),
    per_page: int = Query(5, ge=1, le=100),
    db: Session = Depends(get_db)
):
    data = paginate(db.query(Doctor), page, per_page)
    data["data"] = [DoctorOut.model_validate(d) for d in data["data"]]
    return data


@app.get("/api/doctors/{id}", response_model=DoctorOut)
def get_doctor(id: int, db: Session = Depends(get_db)):
    doctor = db.get(Doctor, id)

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    return doctor


@app.post("/api/doctors", response_model=DoctorOut, status_code=status.HTTP_201_CREATED)
def create_doctor(
    payload: DoctorCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doctor = Doctor(**payload.model_dump())

    db.add(doctor)
    db.commit()
    db.refresh(doctor)

    return doctor


@app.patch("/api/doctors/{id}", response_model=DoctorOut)
def update_doctor(
    id: int,
    payload: DoctorUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doctor = db.get(Doctor, id)

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(doctor, key, value)

    db.commit()
    db.refresh(doctor)

    return doctor


@app.delete("/api/doctors/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_doctor(
    id: int,
    db: Session = Depends(get_db),
    admin_user: User = Depends(get_admin_user)
):
    doctor = db.get(Doctor, id)

    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")

    db.delete(doctor)
    db.commit()

    return None



@app.get("/api/patients", response_model=dict)
def get_patients(
    search: str = "",
    page: int = Query(1, ge=1),
    per_page: int = Query(5, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Patient)

    if search:
        query = query.filter(
            or_(
                Patient.first_name.contains(search),
                Patient.last_name.contains(search),
                Patient.phone.contains(search)
            )
        )

    data = paginate(query, page, per_page)
    data["data"] = [PatientOut.model_validate(p) for p in data["data"]]

    return data


@app.get("/api/patients/{id}", response_model=PatientOut)
def get_patient(id: int, db: Session = Depends(get_db)):
    patient = db.get(Patient, id)

    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    return patient


@app.post("/api/patients", response_model=PatientOut, status_code=status.HTTP_201_CREATED)
def create_patient(
    payload: PatientCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    patient = Patient(**payload.model_dump())

    db.add(patient)
    db.commit()
    db.refresh(patient)

    return patient


@app.patch("/api/patients/{id}", response_model=PatientOut)
def update_patient(
    id: int,
    payload: PatientUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    patient = db.get(Patient, id)

    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(patient, key, value)

    db.commit()
    db.refresh(patient)

    return patient


@app.delete("/api/patients/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_patient(
    id: int,
    db: Session = Depends(get_db),
    admin_user: User = Depends(get_admin_user)
):
    patient = db.get(Patient, id)

    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    db.delete(patient)
    db.commit()

    return None


@app.get("/api/appointments", response_model=dict)
def get_appointments(
    search: str = "",
    page: int = Query(1, ge=1),
    per_page: int = Query(5, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Appointment).join(Patient).join(Doctor)

    if search:
        query = query.filter(
            or_(
                Patient.first_name.contains(search),
                Patient.last_name.contains(search),
                Doctor.first_name.contains(search),
                Doctor.last_name.contains(search)
            )
        )

    data = paginate(query, page, per_page)
    data["data"] = [AppointmentOut.model_validate(a) for a in data["data"]]

    return data


@app.get("/api/appointments/{id}", response_model=AppointmentOut)
def get_appointment(id: int, db: Session = Depends(get_db)):
    appointment = db.get(Appointment, id)

    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    return appointment


@app.post("/api/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(
    payload: AppointmentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    check_doctor_exists(db, payload.doctor_id)
    check_patient_exists(db, payload.patient_id)

    appointment = Appointment(
        doctor_id=payload.doctor_id,
        patient_id=payload.patient_id,
        date=payload.date or datetime.utcnow()
    )

    db.add(appointment)
    db.commit()
    db.refresh(appointment)

    return appointment


@app.patch("/api/appointments/{id}", response_model=AppointmentOut)
def update_appointment(
    id: int,
    payload: AppointmentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    appointment = db.get(Appointment, id)

    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    data = payload.model_dump(exclude_unset=True)

    if "doctor_id" in data:
        check_doctor_exists(db, data["doctor_id"])

    if "patient_id" in data:
        check_patient_exists(db, data["patient_id"])

    for key, value in data.items():
        setattr(appointment, key, value)

    db.commit()
    db.refresh(appointment)

    return appointment


@app.delete("/api/appointments/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_appointment(
    id: int,
    db: Session = Depends(get_db),
    admin_user: User = Depends(get_admin_user)
):
    appointment = db.get(Appointment, id)

    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    db.delete(appointment)
    db.commit()

    return None


@app.get("/api/stats")
def stats(db: Session = Depends(get_db)):
    total_patients = db.query(func.count(Patient.id)).scalar()
    total_doctors = db.query(func.count(Doctor.id)).scalar()
    total_appointments = db.query(func.count(Appointment.id)).scalar()

    avg_per_doctor = total_appointments / total_doctors if total_doctors else 0

    return {
        "patients": total_patients,
        "doctors": total_doctors,
        "appointments": total_appointments,
        "avg_appointments_per_doctor": avg_per_doctor
    }



def init_db(db: Session):
    if db.query(User).count() == 0:
        admin = User(
            username="admin",
            email="admin@example.com",
            hashed_password=get_password_hash("admin123"),
            role=UserRole.admin.value,
            is_active=True
        )

        user = User(
            username="user",
            email="user@example.com",
            hashed_password=get_password_hash("user123"),
            role=UserRole.user.value,
            is_active=True
        )

        db.add_all([admin, user])

    if db.query(Doctor).count() == 0:
        db.add_all([
            Doctor(first_name="John", last_name="Doe"),
            Doctor(first_name="Alice", last_name="Smith"),
        ])

    if db.query(Patient).count() == 0:
        db.add_all([
            Patient(first_name="Oleg", last_name="Melnyk", phone="111"),
            Patient(first_name="Anna", last_name="Ivanova", phone="222"),
        ])

    db.commit()

    if db.query(Appointment).count() == 0:
        first_doctor = db.query(Doctor).first()
        first_patient = db.query(Patient).first()

        if first_doctor and first_patient:
            db.add(
                Appointment(
                    doctor_id=first_doctor.id,
                    patient_id=first_patient.id,
                    date=datetime.utcnow()
                )
            )

            db.commit()


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()