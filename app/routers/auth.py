from fastapi import APIRouter, HTTPException, status, Depends
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr
from sqlmodel import Session, select, text
from app.database.config import get_db_session
from app.database.models import UtilisateurAdministration, CompteChefTerrain, ChefCentre, CompteApprenant, Apprenant 
from app.core.security import get_password_hash, verify_password, create_access_token
from typing import List, Optional
from datetime import date, datetime, timedelta
import re
import random
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from app.routers.chefs import SMTP_SERVER, SMTP_PORT, SMTP_USER, SMTP_PASSWORD

router = APIRouter()

class UserRegister(BaseModel):
    email: EmailStr
    password: str

class ChefRegisterIn(BaseModel):
    username: str
    email: EmailStr
    password: str    

class UserOut(BaseModel):
    id_admin: Optional[int] = None
    email_professionnel: str
    role_applicatif: str

class AdminResetIn(BaseModel):
    email: EmailStr
    new_password: str
    secret_key: str

class ChangeAdminPasswordIn(BaseModel):
    email: EmailStr
    ancien_password: str
    nouveau_password: str

class ApprenantRegisterIn(BaseModel):
    im_apprenant: str
    nom_apprenant: str
    email: EmailStr
    cin: Optional[str] = None
    password: str

class ApprenantLoginIn(BaseModel):
    identifiant: str  
    password: str

CODES_REINITIALISATION = {}

class DemandeResetCodeIn(BaseModel):
    email: EmailStr
    type_compte: str 

class ConfirmerResetPasswordIn(BaseModel):
    email: EmailStr
    type_compte: str  
    code: str
    nouveau_password: str


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_admin(user_in: UserRegister, db: Session = Depends(get_db_session)):
    statement = select(UtilisateurAdministration).where(UtilisateurAdministration.email_professionnel == user_in.email)
    existing_user = db.exec(statement).first()
    
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="⚠️ Erreur : Un compte administrateur existe déjà avec cette adresse e-mail professionnelle."
        )
    
    hashed_password = get_password_hash(user_in.password)
    
    nouvel_admin = UtilisateurAdministration(
        email_professionnel=user_in.email,
        password_hashed=hashed_password,
        role_applicatif="ADMIN_DRETFP"
    )
    
    db.add(nouvel_admin)
    db.commit()
    db.refresh(nouvel_admin)
    
    return {
        "status": "success",
        "message": "Compte d'administration centrale créé avec succès !",
        "email": nouvel_admin.email_professionnel
    }

@router.post("/register-chef", status_code=status.HTTP_201_CREATED)
def inscrire_compte_chef_de_centre(info_in: ChefRegisterIn, db: Session = Depends(get_db_session)):
    username_nettoye = info_in.username.strip().lower()
    
    chef_officiel = db.exec(select(ChefCentre).where(ChefCentre.username == username_nettoye)).first()
    if not chef_officiel:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="❌ Accès refusé : Votre identifiant officiel n'est pas répertorié par la DRETFP. Contactez votre Direction."
        )
    
    compte_existant = db.exec(select(CompteChefTerrain).where(CompteChefTerrain.email_liaison == info_in.email)).first()
    if compte_existant:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="⚠️ Un compte de gestion de terrain est déjà associé à cette adresse e-mail."
        )
    
    nouveau_chef = CompteChefTerrain(
        username_officiel=username_nettoye,
        email_liaison=info_in.email,
        password_hashed=get_password_hash(info_in.password), 
        etablissement_id=chef_officiel.id_etablissement,
        role_applicatif="AGENT_CENTRE",
        est_en_ligne=True
    )
    
    db.add(nouveau_chef)
    db.commit()
    return {"status": "success", "message": "Fiche de poste activée avec succès ! Votre espace terrain est opérationnel."}

@router.post("/login")
def login_user(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db_session)):
    identifiant = form_data.username.strip()
    
    admin_user = db.exec(select(UtilisateurAdministration).where(UtilisateurAdministration.email_professionnel == identifiant)).first()
    
    if admin_user and verify_password(form_data.password, admin_user.password_hashed):
        token = create_access_token(subject=admin_user.email_professionnel, role=admin_user.role_applicatif)
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": admin_user.role_applicatif,
            "centre_affectation": None
        }
        
    chef_user = db.exec(select(CompteChefTerrain).where(CompteChefTerrain.email_liaison == identifiant)).first()
    if not chef_user:
        chef_user = db.exec(select(CompteChefTerrain).where(CompteChefTerrain.username_officiel == identifiant.lower())).first()
        
    if chef_user and verify_password(form_data.password, chef_user.password_hashed):
        chef_user.est_en_ligne = True
        db.add(chef_user)
        db.commit()
        db.refresh(chef_user)

        token = create_access_token(subject=chef_user.email_liaison, role=chef_user.role_applicatif)
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": chef_user.role_applicatif,
            "centre_affectation": str(chef_user.etablissement_id),
            "username": chef_user.username_officiel
        }
        
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Identifiants incorrects ou rôle non homologué sur les serveurs de la DRETFP."
    )

@router.get("/utilisateurs", response_model=List[UserOut], status_code=status.HTTP_200_OK)
def lister_tous_les_utilisateurs_bureau(db: Session = Depends(get_db_session)):
    """
    Récupère exclusivement la liste des comptes rattachés au corps
    d'administration centrale de la DRETFP Amoron'i Mania.
    """
    requete_sql = select(UtilisateurAdministration).order_by(UtilisateurAdministration.id_admin.desc())
    liste_utilisateurs = db.exec(requete_sql).all()
    
    return liste_utilisateurs


@router.post("/reset-admin-password", status_code=status.HTTP_200_OK)
def reinitialiser_mot_de_passe_admin(data: AdminResetIn, db: Session = Depends(get_db_session)):
    if data.secret_key != "DRETFP_AMORONIMANIA_2026":
        raise HTTPException(status_code=403, detail="Clé de sécurité de la Direction invalide.")
        
    admin = db.exec(select(UtilisateurAdministration).where(UtilisateurAdministration.email_professionnel == data.email)).first()
    if not admin:
        raise HTTPException(status_code=404, detail="Aucun compte administrateur trouvé avec cet e-mail.")
        
    admin.password_hashed = get_password_hash(data.new_password)
    db.add(admin)
    db.commit()
    return {"status": "success", "message": "Mot de passe administrateur réinitialisé avec succès."}


@router.put("/change-admin-password", status_code=status.HTTP_200_OK)
def modifier_mot_de_passe_admin(data: ChangeAdminPasswordIn, db: Session = Depends(get_db_session)):
    admin = db.exec(
        select(UtilisateurAdministration).where(UtilisateurAdministration.email_professionnel == data.email.strip())
    ).first()
    
    if not admin:
        raise HTTPException(status_code=404, detail="Compte administrateur introuvable.")
        
    if not verify_password(data.ancien_password, admin.password_hashed):
        raise HTTPException(status_code=400, detail="L'ancien mot de passe saisi est incorrect.")
        
    if len(data.nouveau_password) < 6:
        raise HTTPException(status_code=400, detail="Le nouveau mot de passe doit contenir au moins 6 caractères.")
        
    admin.password_hashed = get_password_hash(data.nouveau_password)
    db.add(admin)
    db.commit()
    
    return {"status": "success", "message": "Mot de passe mis à jour avec succès dans la base centrale."}


def calculer_age_depuis_bdd(date_naiss_str: str) -> int:
    try:
        txt = str(date_naiss_str).strip().split(" ")[0]
        if "/" in txt:
            j, m, a = txt.split("/")
            dob = date(int(a), int(m), int(j))
        else:
            a, m, j = txt.split("-")
            dob = date(int(a), int(m), int(j))
        today = date.today()
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    except Exception:
        return 0

@router.get("/verifier-apprenant/{im_apprenant}")
def verifier_eligibilite_apprenant(im_apprenant: str, db: Session = Depends(get_db_session)):
    im_propre = im_apprenant.strip().upper()
    candidat = db.exec(select(Apprenant).where(Apprenant.im_apprenant == im_propre)).first()
    if not candidat:
        return {"existe": False}

    age = calculer_age_depuis_bdd(candidat.date_naiss)
    return {
        "existe": True,
        "nom_apprenant": candidat.nom_apprenant,
        "prenom_apprenant": candidat.prenom_apprenant,
        "age": age,
        "est_majeur": age >= 18,
        "titres_retires": getattr(candidat, "titres_retires", "") or ""
    }
    
@router.post("/register-apprenant", status_code=status.HTTP_201_CREATED)
def inscrire_apprenant(data: ApprenantRegisterIn, db: Session = Depends(get_db_session)):
    im_propre = data.im_apprenant.strip().upper()
    nom_saisi = data.nom_apprenant.strip().upper()

    candidat = db.exec(select(Apprenant).where(Apprenant.im_apprenant == im_propre)).first()
    if not candidat:
        raise HTTPException(
            status_code=404,
            detail="❌ Création impossible : Ce numéro matricule (IM) n'existe pas dans la base de données de la DRETFP."
        )

    nom_bdd = str(candidat.nom_apprenant or "").strip().upper()
    if nom_saisi not in nom_bdd and nom_bdd not in nom_saisi:
        raise HTTPException(
            status_code=400,
            detail="❌ Création impossible : Le nom saisi ne correspond pas au matricule enregistré."
        )

    age_candidat = calculer_age_depuis_bdd(candidat.date_naiss)
    cin_nettoye = re.sub(r"\s+", "", str(data.cin or "")).strip()

    if age_candidat >= 18:
        if not cin_nettoye:
            raise HTTPException(
                status_code=400,
                detail=f"⚠️ Vous avez {age_candidat} ans (majeur) : votre numéro CIN (12 chiffres) est obligatoire pour créer votre compte."
            )
        if not re.match(r"^\d{12}$", cin_nettoye):
            raise HTTPException(
                status_code=400,
                detail="❌ Le numéro CIN doit contenir exactement 12 chiffres (norme Madagascar)."
            )
    else:
        cin_nettoye = None

    if db.exec(select(CompteApprenant).where(CompteApprenant.im_apprenant == im_propre)).first():
        raise HTTPException(status_code=400, detail="⚠️ Un compte est déjà activé pour ce matricule. Veuillez vous connecter.")

    if db.exec(select(CompteApprenant).where(CompteApprenant.email_apprenant == data.email.strip().lower())).first():
        raise HTTPException(status_code=400, detail="⚠️ Cette adresse e-mail est déjà utilisée.")

    nouveau_compte = CompteApprenant(
        im_apprenant=im_propre,
        nom_complet=f"{candidat.nom_apprenant} {candidat.prenom_apprenant or ''}".strip(),
        email_apprenant=data.email.strip().lower(),
        cin=cin_nettoye,
        password_hashed=get_password_hash(data.password)
    )
    db.add(nouveau_compte)
    db.commit()
    return {
        "status": "success",
        "message": "✅ Compte diplômé créé avec succès ! Vous pouvez maintenant vous connecter et déposer votre demande."
    }


@router.post("/login-apprenant")
def connecter_apprenant(data: ApprenantLoginIn, db: Session = Depends(get_db_session)):
    ident = data.identifiant.strip()
    compte = db.exec(
        select(CompteApprenant).where(
            (CompteApprenant.im_apprenant == ident.upper()) |
            (CompteApprenant.email_apprenant == ident.lower())
        )
    ).first()

    if not compte or not verify_password(data.password, compte.password_hashed):
        raise HTTPException(status_code=401, detail="❌ Matricule/E-mail ou mot de passe incorrect.")

    titres_retires = ""
    try:
        row_app = db.execute(
            text("SELECT titres_retires FROM apprenants WHERE im_apprenant = :im"),
            {"im": compte.im_apprenant}
        ).first()
        if row_app and row_app[0]:
            titres_retires = str(row_app[0]).strip()
    except Exception:
        pass

    return {
        "status": "success",
        "apprenant": {
            "im_apprenant": compte.im_apprenant,
            "nom_complet": compte.nom_complet,
            "email": compte.email_apprenant,
            "cin": getattr(compte, "cin", None),
            "titres_retires": titres_retires
        }
    }




@router.post("/demander-code-reset", status_code=status.HTTP_200_OK)
def demander_code_reinitialisation(data: DemandeResetCodeIn, db: Session = Depends(get_db_session)):
    email_propre = data.email.strip().lower()
    type_c = data.type_compte.strip().lower()

    if type_c == "chef":
        compte = db.exec(select(CompteChefTerrain).where(CompteChefTerrain.email_liaison == email_propre)).first()
        nom_dest = compte.username_officiel if compte else ""
    elif type_c == "apprenant":
        compte = db.exec(select(CompteApprenant).where(CompteApprenant.email_apprenant == email_propre)).first()
        nom_dest = compte.nom_complet if compte else ""
    else:
        raise HTTPException(status_code=400, detail="Type de compte invalide.")

    if not compte:
        raise HTTPException(
            status_code=404,
            detail="❌ Aucun compte activé n'est associé à cette adresse e-mail."
        )

    code_otp = str(random.randint(100000, 999999))
    CODES_REINITIALISATION[f"{type_c}:{email_propre}"] = {
        "code": code_otp,
        "expire": datetime.utcnow() + timedelta(minutes=15)
    }

    msg = MIMEMultipart()
    msg['From'] = f"DRETFP Amoron'i Mania <{SMTP_USER}>"
    msg['To'] = email_propre
    msg['Subject'] = "Code de réinitialisation de mot de passe — DRETFP"

    corps = f"""Bonjour {nom_dest},

Vous avez demandé la réinitialisation de votre mot de passe sur le portail de la DRETFP Amoron'i Mania.

Voici votre code de vérification (valable 15 minutes) :
👉 {code_otp}

Si vous n'êtes pas à l'origine de cette demande, ignorez simplement ce message.

Cordialement,
La Direction Régionale (DRETFP) Amoron'i Mania."""
    msg.attach(MIMEText(corps, 'plain', 'utf-8'))

    try:
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=15)
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)
        server.quit()
        return {"status": "success", "message": f"✅ Un code de vérification à 6 chiffres a été envoyé à {email_propre}."}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Erreur d'envoi d'e-mail : {str(e)}")


@router.post("/confirmer-reset-password", status_code=status.HTTP_200_OK)
def confirmer_reinitialisation_mot_de_passe(data: ConfirmerResetPasswordIn, db: Session = Depends(get_db_session)):
    email_propre = data.email.strip().lower()
    type_c = data.type_compte.strip().lower()
    cle = f"{type_c}:{email_propre}"

    if len(data.nouveau_password) < 6:
        raise HTTPException(status_code=400, detail="Le nouveau mot de passe doit contenir au moins 6 caractères.")

    entree_otp = CODES_REINITIALISATION.get(cle)
    if not entree_otp:
        raise HTTPException(status_code=400, detail="❌ Aucune demande de code en cours pour cet e-mail.")

    if datetime.utcnow() > entree_otp["expire"]:
        del CODES_REINITIALISATION[cle]
        raise HTTPException(status_code=400, detail="⚠️ Ce code a expiré (15 min dépassées). Demandez un nouveau code.")

    if entree_otp["code"] != data.code.strip():
        raise HTTPException(status_code=400, detail="❌ Code de vérification incorrect.")

    if type_c == "chef":
        compte = db.exec(select(CompteChefTerrain).where(CompteChefTerrain.email_liaison == email_propre)).first()
    else:
        compte = db.exec(select(CompteApprenant).where(CompteApprenant.email_apprenant == email_propre)).first()

    if not compte:
        raise HTTPException(status_code=404, detail="Compte introuvable.")

    compte.password_hashed = get_password_hash(data.nouveau_password)
    db.add(compte)
    db.commit()

    del CODES_REINITIALISATION[cle]
    return {"status": "success", "message": "✅ Mot de passe mis à jour avec succès ! Vous pouvez maintenant vous connecter."}
