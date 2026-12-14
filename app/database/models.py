from typing import Optional
from sqlmodel import SQLModel, Field, Relationship
from datetime import datetime

class Apprenant(SQLModel, table=True):
    __tablename__ = "apprenants"

    id_apprenant: Optional[int] = Field(default=None, primary_key=True)
    im_apprenant: str = Field(unique=True, index=True)
    nom_apprenant: str
    prenom_apprenant: str
    date_naiss: str
    lieu_naiss: str
    examen_id: str 
    etablissement_id: str
    secteur_id: str
    filiere_id: str 
    metier_id: str  
    session: int  
    mention: Optional[str] = Field(default=None)   
    progression: Optional[str] = Field(default="EN_ATTENTE_VALIDATION")
    titres_retires: Optional[str] = Field(default="") 

class DemandeTitre(SQLModel, table=True):
    __tablename__ = "demandes_titres"
    
    id_demande: Optional[int] = Field(default=None, primary_key=True)
    im_apprenant: str
    nom_complet: str 
    session: int
    type_document: str 
    statut: str 


class User(SQLModel, table=True):
    __tablename__ = "users"

    id_user: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True) 
    password_hashed: str                        
    role: str                                  
    centre_affectation: Optional[str] = Field(default=None) 
    date_creation: str = Field(default_factory=lambda: datetime.now().strftime("%d/%m/%Y à %H:%M"))


class Etablissement(SQLModel, table=True):
    __tablename__ = "etablissements"

    id_centre: Optional[int] = Field(default=None, primary_key=True)
    code_centre: str = Field(unique=True, index=True) 
    nom_etablissement: str                            
    localisation_district: str                        
    contact: str                                      
    email: str                                        
    statut: str = Field(default="Actif")
    date_enregistrement: str = Field(default_factory=lambda: datetime.now().strftime("%d/%m/%Y à %H:%M"))

class Secteur(SQLModel, table=True):
    __tablename__ = "secteurs"

    id_secteur: Optional[int] = Field(default=None, primary_key=True)
    nom_secteur: str
    etablissement_id: int = Field(index=True)
    description_sec: Optional[str] = None

class EtablissementSecteur(SQLModel, table=True):
    __tablename__ = "etablissement_secteurs"

    id_etablissement: int = Field(primary_key=True, index=True)
    id_secteur: int = Field(primary_key=True, index=True)

class Filiere(SQLModel, table=True):
    __tablename__ = "filieres"

    id_filiere: Optional[int] = Field(default=None, primary_key=True)
    nom_filiere: str
    description_fil: Optional[str] = None
    secteur_id: int = Field(index=True) 


class Metier(SQLModel, table=True):
    __tablename__ = "metiers"

    id_metier: Optional[int] = Field(default=None, primary_key=True)
    nom_metier: str
    description_met: Optional[str] = None
    filiere_id: int = Field(index=True) 

class Examen(SQLModel, table=True):
    __tablename__ = "examens"
    
    id_examen: Optional[int] = Field(default=None, primary_key=True)
    nom_exam: str
    description_exam: Optional[str] = None  

class ChefCentre(SQLModel, table=True):
    __tablename__ = "chefs_centre"

    id_chefcentre: Optional[int] = Field(default=None, primary_key=True)
    nom_chefcentre: str
    prenom_chefcentre: Optional[str] = Field(default=None)
    username: str = Field(unique=True, index=True)
    tel_chefcentre: Optional[str] = Field(default=None)
    mail_chefcentre: Optional[str] = Field(default=None)
    id_etablissement: int = Field(index=True)


class Note(SQLModel, table=True):
    __tablename__ = "notes"

    id_note: Optional[int] = Field(default=None, primary_key=True, index=True)
    id_apprenant: int = Field(foreign_key="apprenants.id_apprenant", nullable=False)
    id_matiere: int = Field(foreign_key="matieres.id_matiere", nullable=False)
    note_sur_20: float = Field(default=0.0)
    date_saisie: datetime = Field(default_factory=datetime.utcnow)


class UtilisateurAdministration(SQLModel, table=True):
    __tablename__ = "utilisateurs_administration"
    
    id_admin: Optional[int] = Field(default=None, primary_key=True, index=True)
    email_professionnel: str = Field(unique=True, index=True, nullable=False)
    password_hashed: str = Field(nullable=False)
    role_applicatif: str = Field(default="ADMIN_DRETFP")
    date_creation: datetime = Field(default_factory=datetime.utcnow)


class CompteChefTerrain(SQLModel, table=True):
    __tablename__ = "comptes_chefs_terrain"
    
    id_compte_chef: Optional[int] = Field(default=None, primary_key=True, index=True)
    username_officiel: str = Field(unique=True, index=True, nullable=False)
    email_liaison: str = Field(unique=True, index=True, nullable=False)
    password_hashed: str = Field(nullable=False)
    etablissement_id: int = Field(index=True, nullable=False)
    role_applicatif: str = Field(default="AGENT_CENTRE")
    statut_compte: str = Field(default="ACTIF")
    date_activation: datetime = Field(default_factory=datetime.utcnow)
    est_en_ligne: bool = Field(default=False)

class HistoriqueEvenement(SQLModel, table=True):
    __tablename__ = "historique_evenements"
    
    id_historique: Optional[int] = Field(default=None, primary_key=True, index=True)
    acteur: str = Field(nullable=False)
    role_acteur: str = Field(nullable=False)
    action_effectuee: str = Field(nullable=False)
    details: Optional[str] = Field(default=None)
    date_evenement: datetime = Field(default_factory=datetime.utcnow)

class DocumentCentre(SQLModel, table=True):
    __tablename__ = "documents_centres"
    
    id_document: Optional[int] = Field(default=None, primary_key=True, index=True)
    id_etablissement: int = Field(nullable=False)
    chef_username: str = Field(nullable=False)
    nom_fichier: str = Field(nullable=False)
    type_fichier: str = Field(nullable=False)
    chemin_stockage: str = Field(nullable=False)
    date_envoi: datetime = Field(default_factory=datetime.utcnow)

class Matiere(SQLModel, table=True):
    __tablename__ = "matieres"

    id_matiere: Optional[int] = Field(default=None, primary_key=True, index=True)
    id_examen: int = Field(nullable=False, index=True)
    nom_matiere: str = Field(nullable=False)
    coefficient: int = Field(default=1)
    type_epreuve: str = Field(default="Écrite")

class CompteApprenant(SQLModel, table=True):
    __tablename__ = "comptes_apprenants"
    id_compte: Optional[int] = Field(default=None, primary_key=True)
    im_apprenant: str = Field(index=True, unique=True)
    nom_complet: str
    email_apprenant: str = Field(index=True, unique=True)
    cin: Optional[str] = Field(default=None, max_length=20)
    password_hashed: str
