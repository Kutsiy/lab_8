from fastapi import FastAPI, Depends, HTTPException, Query, status
from sqlalchemy import create_engine, Column, Integer, String, ForeignKey, DateTime, func
from sqlalchemy.orm import sessionmaker, declarative_base, relationship, Session
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

DATABASE_URL = "sqlite:///./clinic.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

app = FastAPI()

class Doctor(Base):
    __tablename__ = "doctors"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String)
    last_name = Column(String)

    appointments = relationship("Appointment", back_populates="doctor")


class Patient(Base):
    __tablename__ = "patients"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String)
    last_name = Column(String)
    phone = Column(String)

    appointments = relationship("Appointment", back_populates="patient")


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True, index=True)
    doctor_id = Column(Integer, ForeignKey("doctors.id"))
    patient_id = Column(Integer, ForeignKey("patients.id"))
    date = Column(DateTime, default=datetime.utcnow)

    doctor = relationship("Doctor", back_populates="appointments")
    patient = relationship("Patient", back_populates="appointments")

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
    first_name: Optional[str]
    last_name: Optional[str]
    phone: Optional[str]


class PatientOut(BaseModel):
    id: int
    first_name: str
    last_name: str
    phone: str

    class Config:
        from_attributes = True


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
        raise HTTPException(404, "Doctor not found")
    return doctor


@app.get("/api/patients", response_model=dict)
def get_patients(
    search: str = "",
    page: int = Query(1, ge=1),
    per_page: int = Query(5, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Patient)

    if search:
        query = query.filter(Patient.first_name.contains(search))

    data = paginate(query, page, per_page)
    data["data"] = [PatientOut.model_validate(p) for p in data["data"]]

    return data


@app.get("/api/patients/{id}", response_model=PatientOut)
def get_patient(id: int, db: Session = Depends(get_db)):
    patient = db.get(Patient, id)
    if not patient:
        raise HTTPException(404, "Patient not found")
    return patient


@app.post("/api/patients", response_model=PatientOut, status_code=201)
def create_patient(payload: PatientCreate, db: Session = Depends(get_db)):
    patient = Patient(**payload.model_dump())

    db.add(patient)
    db.commit()
    db.refresh(patient)

    return patient


@app.put("/api/patients/{id}", response_model=PatientOut)
def update_patient(id: int, payload: PatientUpdate, db: Session = Depends(get_db)):
    patient = db.get(Patient, id)

    if not patient:
        raise HTTPException(404, "Patient not found")

    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(patient, key, value)

    db.commit()
    db.refresh(patient)

    return patient


@app.delete("/api/patients/{id}", status_code=204)
def delete_patient(id: int, db: Session = Depends(get_db)):
    patient = db.get(Patient, id)

    if not patient:
        raise HTTPException(404, "Patient not found")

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
            Patient.first_name.contains(search) |
            Doctor.first_name.contains(search)
        )

    data = paginate(query, page, per_page)
    data["data"] = [AppointmentOut.model_validate(a) for a in data["data"]]

    return data


@app.get("/api/appointments/{id}", response_model=AppointmentOut)
def get_appointment(id: int, db: Session = Depends(get_db)):
    appt = db.get(Appointment, id)
    if not appt:
        raise HTTPException(404, "Appointment not found")
    return appt


@app.get("/api/stats")
def stats(db: Session = Depends(get_db)):
    total_patients = db.query(func.count(Patient.id)).scalar()
    total_doctors = db.query(func.count(Doctor.id)).scalar()
    total_appointments = db.query(func.count(Appointment.id)).scalar()

    avg_per_doctor = (
        total_appointments / total_doctors if total_doctors else 0
    )

    return {
        "patients": total_patients,
        "doctors": total_doctors,
        "appointments": total_appointments,
        "avg_appointments_per_doctor": avg_per_doctor
    }


def init_db(db: Session):
    if db.query(Doctor).count() == 0:
        db.add_all([
            Doctor(first_name='John', last_name='Doe'),
            Doctor(first_name='Alice', last_name='Smith'),
        ])

    if db.query(Patient).count() == 0:
        db.add_all([
            Patient(first_name='Oleg', last_name='Melnyk', phone='111'),
            Patient(first_name='Anna', last_name='Ivanova', phone='222'),
        ])

    db.commit()


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    init_db(db)
    db.close()