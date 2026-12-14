from fastapi import APIRouter, HTTPException, status, Depends, BackgroundTasks
from sqlmodel import Session, select, text
from pydantic import BaseModel
from typing import List, Optional, Any 
from datetime import datetime
from app.database.config import get_db_session
from app.database.models import DemandeTitre, Apprenant
from sqlalchemy import inspect
import re 
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from app.routers.chefs import SMTP_SERVER, SMTP_PORT, SMTP_USER, SMTP_PASSWORD
import time

router = APIRouter()

class DemandeCreate(BaseModel):
    im_apprenant: Any
    nom_complet: Any
    type_document: Any
    centre_examen: Optional[Any] = ""
    statut: Optional[Any] = "EN_COURS"

class DemandeTransfertIn(BaseModel):
    im_apprenant: Any
    nom_apprenant: Any
    prenom_apprenant: Optional[Any] = ""
    session: Any
    type_document: Any
    statut: Optional[Any] = "EN_COURS"

@router.get("/liste")
def lister_toutes_les_demandes_de_titres(db: Session = Depends(get_db_session)):
    try:
        inspect_query = text("SHOW COLUMNS FROM demandes_titres")
        resultats_colonnes = db.execute(inspect_query).all()
        colonnes_existantes = [col[0] for col in resultats_colonnes]

        champs_souhaites = [
            "id_demande",
            "im_apprenant",
            "nom_complet",
            "session",
            "type_document",
            "statut",
            "centre_examen",
            "date_depot"
        ]
        champs_valides = [c for c in champs_souhaites if c in colonnes_existantes]

        champs_sql = ", ".join(champs_valides)
        ordre_tri = "ORDER BY id_demande DESC" if "id_demande" in colonnes_existantes else ""

        query_brute = text(f"SELECT {champs_sql} FROM demandes_titres {ordre_tri}")
        resultat = db.execute(query_brute).mappings().all()

        sessions_par_im = {}
        try:
            rows_app = db.execute(text("SELECT im_apprenant, session FROM apprenants")).all()
            for r_app in rows_app:
                if r_app[0] and r_app[1]:
                    sessions_par_im[str(r_app[0]).strip().upper()] = r_app[1]
        except Exception:
            pass

        cins_par_im = {}
        try:
            rows_comptes = db.execute(text("SELECT im_apprenant, cin FROM comptes_apprenants")).all()
            for r_c in rows_comptes:
                if r_c[0] and r_c[1]:
                    cins_par_im[str(r_c[0]).strip().upper()] = str(r_c[1]).strip()
        except Exception:
            pass

        liste_finale = []
        for row in resultat:
            d_dict = dict(row)
            im_courant = str(d_dict.get("im_apprenant") or "").strip().upper()
            session_val = d_dict.get("session") or sessions_par_im.get(im_courant) or 2026
            d_dict["session"] = session_val
            d_dict["cin"] = cins_par_im.get(im_courant) or None
            liste_finale.append(d_dict)

        return liste_finale

    except Exception as e:
        print(f"❌ Erreur lors du chargement des demandes : {e}")
        raise HTTPException(status_code=500, detail=f"Erreur lecture demandes : {str(e)}")
 
@router.post("/creer", status_code=status.HTTP_201_CREATED)
def creer_nouvelle_demande_administrative(demande_in: DemandeCreate, db: Session = Depends(get_db_session)):
    
    im_propre = str(demande_in.im_apprenant).strip().upper()
    type_propre = str(demande_in.type_document).strip().upper()
    nom_propre = str(demande_in.nom_complet).strip().upper()
    centre_propre = str(demande_in.centre_examen).strip().upper() if demande_in.centre_examen else "CENTRE REGIONAL"

    def famille_document(doc_str: str) -> str:
        txt = str(doc_str or "").upper().replace("_", " ").replace("É", "E").replace("Ô", "O").strip()
        if "ATTESTATION" in txt:
            return "ATTESTATION"
        if "RELEVE" in txt or "NOTE" in txt:
            return "RELEVE"
        if "DIPLOME" in txt:
            return "DIPLOME"
        return txt

    try:
        famille_cible = famille_document(type_propre)

        row_app_tr = db.execute(
            text("SELECT titres_retires FROM apprenants WHERE im_apprenant = :im"),
            {"im": im_propre}
        ).first()
        if row_app_tr and row_app_tr[0]:
            deja_retires = [x.strip().upper() for x in str(row_app_tr[0]).split(",") if x.strip()]
            if famille_cible in deja_retires:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"⛔ Demande bloquée : Ce candidat ({im_propre}) a déjà retiré son document ({famille_cible})."
                )

        demandes_existantes = db.execute(
            text("SELECT type_document FROM demandes_titres WHERE im_apprenant = :im"),
            {"im": im_propre}
        ).all()

        for row_dem in demandes_existantes:
            if famille_document(row_dem[0]) == famille_cible:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"⚠️ Un dossier de type {famille_cible} existe déjà pour ce candidat ({im_propre})."
                )
    except HTTPException:
        raise
    except Exception as e:
        print(f"⚠️ Alerte anti-doublon ignorée : {e}")

    apprenant_concerne = None
    session_app = 2026
    try:
        apprenant_concerne = db.exec(select(Apprenant).where(Apprenant.im_apprenant == im_propre)).first()
        if apprenant_concerne and getattr(apprenant_concerne, "session", None):
            session_app = int(apprenant_concerne.session)
    except Exception:
        pass

    try:
        inspect_query = text("DESCRIBE demandes_titres")
        resultats_les_colonnes = db.execute(inspect_query).all()
        colonnes_reelles = [str(row[0]).lower().strip() for row in resultats_les_colonnes]
        
        toutes_les_valeurs = {
            "im_apprenant": im_propre,
            "nom_complet": nom_propre,
            "session": session_app,
            "type_document": type_propre,
            "centre_examen": centre_propre,
            "statut": "RECU",
            "date_depot": datetime.now().strftime("%d/%m/%Y")
        }
        colonnes_finales = [c for c in toutes_les_valeurs.keys() if c.lower().strip() in colonnes_reelles]
        
        if not colonnes_finales:
            raise Exception("Aucune correspondance de colonne trouvée dans ta table demandes_titres.")

        champs_sql = ", ".join(colonnes_finales)
        parametres_sql = ", ".join([f":{c}" for c in colonnes_finales])
        
        requete_brute = text(f"INSERT INTO demandes_titres ({champs_sql}) VALUES ({parametres_sql})")
        params_execution = {c: toutes_les_valeurs[c] for c in colonnes_finales}
        
        db.execute(requete_brute, params_execution)
        
        if apprenant_concerne:
            try:
                apprenant_concerne.progression = "EN_ATTENTE"
                db.add(apprenant_concerne)
            except Exception as app_err:
                print(f"⚠️ Ignoré : Mise à jour progression apprenant : {app_err}")

        db.commit()
        return {"status": "success", "message": "Demande enregistrée dans la Liste des Demandes !"}
        
    except Exception as e:
        db.rollback()
        print(f"❌ Défaillance lors de l'insertion MySQL : {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur d'écriture BDD : {str(e)}"
        )

@router.put("/envoyer-au-traitement/{id_demande}", status_code=status.HTTP_200_OK)
def envoyer_au_traitement_regional(id_demande: int, db: Session = Depends(get_db_session)):
    demande = db.get(DemandeTitre, id_demande)
    if not demande:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    
    demande.statut = "EN_COURS" 
    db.add(demande)
    db.commit()
    db.refresh(demande)
    return {"status": "success", "message": "Dossier envoyé à la liste de traitement.", "data": demande}


@router.put("/finaliser-signature/{id_demande}", status_code=status.HTTP_200_OK)
def finaliser_signature_titre(id_demande: int, db: Session = Depends(get_db_session)):
    demande = db.get(DemandeTitre, id_demande)
    if not demande:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    
    demande.statut = "TERMINER"  
    db.add(demande)
    db.commit()
    db.refresh(demande)
    return {"status": "success", "message": "Document officiellement imprimé et validé !"}


@router.delete("/supprimer/{id_demande}", status_code=status.HTTP_200_OK)
def supprimer_demande_titre(id_demande: int, db: Session = Depends(get_db_session)):
    verif = db.execute(
        text("SELECT id_demande FROM demandes_titres WHERE id_demande = :id_dem"),
        {"id_dem": id_demande}
    ).first()
    if not verif:
        raise HTTPException(status_code=404, detail="Demande introuvable.")

    db.execute(
        text("DELETE FROM demandes_titres WHERE id_demande = :id_dem"),
        {"id_dem": id_demande}
    )
    db.commit()
    return {"status": "success", "message": "Demande supprimée avec succès."}


@router.put("/annuler/{id_demande}", status_code=status.HTTP_200_OK)
def annuler_demande_titre(id_demande: int, db: Session = Depends(get_db_session)):
    demande = db.get(DemandeTitre, id_demande)
    if not demande:
        raise HTTPException(status_code=404, detail="Demande introuvable.")
    
    if demande.statut == "VALIDE":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="⚠️ Action refusée : Impossible d'annuler une demande déjà validée et signée officiellement."
        )
        
    demande.statut = "EN_ATTENTE" 
    db.add(demande)
    db.commit()
    db.refresh(demande)
    return {"status": "success", "message": "La demande a été réinitialisée au statut En attente.", "data": demande}

@router.post("/creer-depuis-enligne", status_code=status.HTTP_201_CREATED)
def creer_demande_depuis_flux_enligne(demande_in: DemandeTransfertIn, db: Session = Depends(get_db_session)):
    
    statement_doublon = select(DemandeTitre).where(
        (DemandeTitre.im_apprenant == demande_in.im_apprenant) & 
        (DemandeTitre.type_document == demande_in.type_document)
    )
    deja_transferee = db.exec(statement_doublon).first()
    
    if deja_transferee:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"⚠️ Le dossier de type {demande_in.type_document} pour le matricule {demande_in.im_apprenant} a déjà été actionné au Guichet."
        )

    prenom_part = f" {demande_in.prenom_apprenant}" if demande_in.prenom_apprenant else ""
    nom_complet_calcule = f"{demande_in.nom_apprenant.upper()}{prenom_part}"

    nouvelle_demande = DemandeTitre(
        im_apprenant=demande_in.im_apprenant,
        nom_complet=nom_complet_calcule,
        nom_apprenant=demande_in.nom_apprenant.upper(), 
        prenom_apprenant=demande_in.prenom_apprenant,
        session=demande_in.session,
        type_document=demande_in.type_document.upper(),
        statut=demande_in.statut.upper()
    )
    if hasattr(nouvelle_demande, "nom_complet"):
        setattr(nouvelle_demande, "nom_complet", nom_complet_calcule)
        
    db.add(nouvelle_demande)
    
    statement_apprenant = select(Apprenant).where(Apprenant.im_apprenant == demande_in.im_apprenant)
    apprenant_concerne = db.exec(statement_apprenant).first()
    if apprenant_concerne:
        apprenant_concerne.progression = demande_in.statut.upper()
        db.add(apprenant_concerne)

    db.commit()
    db.refresh(nouvelle_demande)
    return {"status": "success", "data": nouvelle_demande}

@router.post("/recevoir-enligne", status_code=status.HTTP_201_CREATED)
def recevoir_demande_depuis_portail_public(demande_in: DemandeTransfertIn, db: Session = Depends(get_db_session)):
    
    im_propre = str(demande_in.im_apprenant).strip().upper()
    nom_saisi = str(demande_in.nom_apprenant).strip().upper()

    pattern_matricule = r"^.{3}-\d{4}-.{3}$"
    if not re.match(pattern_matricule, im_propre):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="❌ Rejet : Le format du numéro matricule est invalide. Structure exigée : XXX-0000-XXX (4 chiffres au milieu)."
        )

    query_apprenant = text("SELECT * FROM apprenants WHERE im_apprenant = :im")
    apprenant_profil = db.execute(query_apprenant, {"im": im_propre}).first()
    if not apprenant_profil:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"❌ Rejet : Le numéro matricule '{im_propre}' n'existe pas dans le registre officiel des diplômés."
        )

    profil_dict = apprenant_profil._asdict()
    id_etablissement_candidat = profil_dict.get("etablissement_id") or profil_dict.get("id_etablissement")
    nom_reel_bdd = str(profil_dict.get("nom_apprenant") or profil_dict.get("nom") or "").strip().upper()
    prenom_eleve_brut = str(profil_dict.get("prenom_apprenant") or profil_dict.get("prenom") or "").strip()
    session_officielle = (
        profil_dict.get("session")
        or profil_dict.get("session_examen")
        or demande_in.session
        or 2026
    )

    if nom_saisi not in nom_reel_bdd and nom_reel_bdd not in nom_saisi:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="❌ Rejet : Les renseignements fournis (Nom et Matricule) ne correspondent à aucun profil valide."
        )

    id_app_bdd = profil_dict.get("id_apprenant") or profil_dict.get("id")
    a_des_notes = False

    for table_notes in ["notes_examens", "notes", "resultats_examens"]:
        try:
            verif_notes = db.execute(
                text(f"SELECT COUNT(*) FROM {table_notes} WHERE apprenant_id = :id_app OR im_apprenant = :im"),
                {"id_app": id_app_bdd, "im": im_propre}
            ).scalar()
            if verif_notes and int(verif_notes) > 0:
                a_des_notes = True
                break
        except Exception:
            continue

    if not a_des_notes:
        mention_bdd = str(profil_dict.get("mention") or "").strip().upper()
        moyenne_bdd = profil_dict.get("moyenne")
        if (mention_bdd and mention_bdd not in ["", "NONE", "EN_ATTENTE", "AJOURNE", "AJOURNÉ"]) or (moyenne_bdd is not None and float(moyenne_bdd) > 0):
            a_des_notes = True

    if not a_des_notes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="❌ Demande impossible : Vos notes d'examen ne sont pas encore enregistrées ou publiées par la DRETFP."
        )   

    type_propre = str(demande_in.type_document).strip().upper()

    def famille_document(doc_str: str) -> str:
        txt = str(doc_str or "").upper().replace("_", " ").replace("É", "E").replace("Ô", "O").strip()
        if "ATTESTATION" in txt:
            return "ATTESTATION"
        if "RELEVE" in txt or "NOTE" in txt:
            return "RELEVE"
        if "DIPLOME" in txt:
            return "DIPLOME"
        return txt

    famille_cible = famille_document(type_propre)

    titres_deja_retires = str(profil_dict.get("titres_retires") or "").upper()
    liste_retires = [x.strip() for x in titres_deja_retires.split(",") if x.strip()]
    if famille_cible in liste_retires:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"⛔ Demande refusée : Vous avez déjà retiré votre {famille_cible} auprès de la DRETFP."
        )

    demandes_existantes = db.execute(
        text("SELECT type_document FROM demandes_titres WHERE im_apprenant = :im"),
        {"im": im_propre}
    ).all()

    for row_dem in demandes_existantes:
        if famille_document(row_dem[0]) == famille_cible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"⚠️ Une demande de {famille_cible} est déjà enregistrée pour ce matricule ({im_propre})."
            )

    prenom_part = f" {prenom_eleve_brut}" if prenom_eleve_brut else ""
    nom_complet_calcule = f"{nom_reel_bdd}{prenom_part}".strip().upper()

    nom_vrai_centre = None
    if id_etablissement_candidat:
        try:
            tous_etabs = db.execute(text("SELECT * FROM etablissements")).fetchall()
            for row_etab in tous_etabs:
                d_etab = row_etab._asdict()
                id_courant = d_etab.get("id_etablissement") or d_etab.get("id") or d_etab.get("id_centre")
                if str(id_courant).strip() == str(id_etablissement_candidat).strip():
                    nom_vrai_centre = str(
                        d_etab.get("nom_etablissement") or d_etab.get("nom") or d_etab.get("libelle") or ""
                    ).strip().upper()
                    break
        except Exception as etab_err:
            print(f"⚠️ Erreur recherche établissement : {etab_err}")

    if not nom_vrai_centre:
        centre_form = str(getattr(demande_in, "centre_examen", "") or "").strip().upper()
        nom_vrai_centre = centre_form if centre_form else "CENTRE REGIONAL DRETFP"

    try:
        import sqlalchemy
        inspecteur = sqlalchemy.inspect(db.bind)
        colonnes_reelles = [col["name"].lower().strip() for col in inspecteur.get_columns("demandes_titres")]
        
        session_int = int(session_officielle)
        valeurs_possibles = {
            "im_apprenant": im_propre,
            "nom_complet": nom_complet_calcule,
            "session": session_int,
            "session_examen": session_int,
            "annee_session": session_int,
            "type_document": type_propre,
            "centre_examen": nom_vrai_centre,
            "statut": "EN_ATTENTE",
            "date_depot": datetime.now().strftime("%d/%m/%Y")
        }
        
        colonnes_finales = [c for c in valeurs_possibles.keys() if c.lower().strip() in colonnes_reelles]
        champs_sql = ", ".join(colonnes_finales)
        parametres_sql = ", ".join([f":{c}" for c in colonnes_finales])
        
        requete_brute = text(f"INSERT INTO demandes_titres ({champs_sql}) VALUES ({parametres_sql})")
        params_execution = {c: valeurs_possibles[c] for c in colonnes_finales}
        
        db.execute(requete_brute, params_execution)
        db.commit()
        return {"status": "success", "message": f"Demande en ligne validée avec succès pour l'établissement : {nom_vrai_centre}"}
        
    except Exception as e:
        db.rollback()
        print(f"❌ Défaillance critique lors du stockage de la demande en ligne : {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur d'écriture BDD : {str(e)}"
        )

@router.put("/imprimer/{id_demande}", status_code=status.HTTP_200_OK)
def valider_et_cloturer_impression_titre(id_demande: int, db: Session = Depends(get_db_session)):
    try:
        verif_query = text("SELECT im_apprenant FROM demandes_titres WHERE id_demande = :id_dem")
        demande_existante = db.execute(verif_query, {"id_dem": id_demande}).first()
        
        if not demande_existante:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="⚠️ Erreur : Cette demande est introuvable dans le répertoire."
            )
            
        im_candidat = demande_existante[0]

        maj_statut_query = text("""
            UPDATE demandes_titres 
            SET statut = 'TERMINER' 
            WHERE id_demande = :id_dem
        """)
        db.execute(maj_statut_query, {"id_dem": id_demande})

        try:
            maj_apprenant_query = text("""
                UPDATE apprenants 
                SET progression = 'TERMINER' 
                WHERE im_apprenant = :im
            """)
            db.execute(maj_apprenant_query, {"im": im_candidat})
        except Exception as app_err:
            print(f"⚠️ Ignoré : Progression apprenant non supportée : {app_err}")

        db.commit()
        return {"status": "success", "message": "Statut de l'impression synchronisé avec succès !"}

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"❌ Crash d'impression BDD : {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur serveur MySQL lors de l'impression : {str(e)}"
        )
    
@router.put("/modifier/{id_demande}", status_code=status.HTTP_200_OK)
def modifier_statut_ou_contenu_demande(id_demande: int, demande_in: DemandeCreate, db: Session = Depends(get_db_session)):
    try:
        verif_query = text("SELECT id_demande FROM demandes_titres WHERE id_demande = :id_dem")
        existe = db.execute(verif_query, {"id_dem": id_demande}).first()
        
        if not existe:
            raise HTTPException(status_code=404, detail="⚠️ Cette demande n'existe pas dans MySQL.")

        maj_query = text("""
            UPDATE demandes_titres 
            SET statut = :statut,
                nom_complet = :nom,
                centre_examen = :centre
            WHERE id_demande = :id_dem
        """)
        
        db.execute(maj_query, {
            "statut": str(demande_in.statut).strip().upper() if demande_in.statut else "OBTENU",
            "nom": str(demande_in.nom_complet).strip().upper(),
            "centre": str(demande_in.centre_examen).strip().upper() if demande_in.centre_examen else "LTP AMBOSITRA",
            "id_dem": id_demande
        })

        try:
            maj_app_query = text("""
                UPDATE apprenants 
                SET progression = :statut
                WHERE im_apprenant = :im
            """)
            db.execute(maj_app_query, {
                "statut": str(demande_in.statut).strip().upper() if demande_in.statut else "OBTENU",
                "im": str(demande_in.im_apprenant).strip()
            })
        except Exception as app_err:
            print(f"⚠️ Progression apprenant non mise à jour : {app_err}")

        db.commit()
        return {"status": "success", "message": "Demande mise à jour avec succès dans MySQL !"}

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"❌ Crash PUT modifier_demande : {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur serveur d'écriture : {str(e)}"
        )
        


def envoyer_email_fin_demande(email_dest: str, nom_complet: str, im: str, type_doc: str):
    msg = MIMEMultipart()
    msg['From'] = f"DRETFP Amoron'i Mania <{SMTP_USER}>"
    msg['To'] = email_dest
    msg['Subject'] = f"✅ Votre demande ({type_doc}) est prête — DRETFP Amoron'i Mania"

    corps = f"""Bonjour {nom_complet} (Matricule : {im}),

Nous avons le plaisir de vous informer que le traitement et l'édition de votre titre officiel ({type_doc}) sont désormais TERMINÉS.

Vous pouvez vous présenter auprès du bureau de la DRETFP Amoron'i Mania muni(e) de votre pièce d'identité (CIN) et de votre numéro matricule pour le retrait.

Cordialement,
La Direction Régionale de l'Enseignement Technique et de la Formation Professionnelle (DRETFP) Amoron'i Mania."""
    
    msg.attach(MIMEText(corps, 'plain', 'utf-8'))

    for tentative in range(1, 3):
        try:
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=20)
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)
            server.quit()
            print(f"📧 Notification de fin envoyée avec succès à {email_dest} ({im})")
            return
        except Exception as e:
            print(f"⚠️ Tentative {tentative}/2 SMTP ({email_dest}) : {e}")
            time.sleep(2)



@router.put("/changer-statut-diplome/{id_demande}", status_code=status.HTTP_200_OK)
def changer_statut_exclusif_diplome(
    id_demande: int,
    statut_cible: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db_session)
):
    try:
        statut_propre = str(statut_cible).strip().upper()
        
        verif_query = text("""
            SELECT im_apprenant, type_document, nom_complet 
            FROM demandes_titres 
            WHERE id_demande = :id_dem
        """)
        existe = db.execute(verif_query, {"id_dem": id_demande}).first()
        
        if not existe:
            raise HTTPException(status_code=404, detail="⚠️ Demande introuvable dans MySQL.")
            
        im_candidat = str(existe[0]).strip().upper()
        type_doc = str(existe[1] or "Titre / Diplôme").strip()
        nom_demande = str(existe[2] or "").strip()

        maj_query = text("""
            UPDATE demandes_titres 
            SET statut = :statut 
            WHERE id_demande = :id_dem
        """)
        db.execute(maj_query, {"statut": statut_propre, "id_dem": id_demande})

        try:
            maj_app_query = text("""
                UPDATE apprenants 
                SET progression = :statut 
                WHERE im_apprenant = :im
            """)
            db.execute(maj_app_query, {"statut": statut_propre, "im": im_candidat})
        except Exception as app_err:
            print(f"⚠️ Ignoré : Synchronisation progression apprenant : {app_err}")

        if statut_propre in ["RETIRE", "RETIRÉ"]:
            try:
                row_retires = db.execute(
                    text("SELECT titres_retires FROM apprenants WHERE im_apprenant = :im"),
                    {"im": im_candidat}
                ).first()
                actuels = str(row_retires[0] or "") if row_retires else ""

                doc_norm = type_doc.upper().replace("_", " ").replace("É", "E").replace("Ô", "O")
                cle_doc = (
                    "ATTESTATION"
                    if "ATTESTATION" in doc_norm
                    else ("RELEVE" if ("RELEVE" in doc_norm or "NOTE" in doc_norm) else "DIPLOME")
                )

                liste_retires = [x.strip() for x in actuels.split(",") if x.strip()]
                if cle_doc not in liste_retires:
                    liste_retires.append(cle_doc)

                db.execute(
                    text("UPDATE apprenants SET titres_retires = :tr, progression = 'RETIRE' WHERE im_apprenant = :im"),
                    {"tr": ",".join(liste_retires), "im": im_candidat}
                )
            except Exception as err_tr:
                print(f"⚠️ Erreur mise à jour titres_retires : {err_tr}")

        db.commit()

        if statut_propre in ["TERMINER", "TERMINÉ"]:
            try:
                compte_query = text("""
                    SELECT email_apprenant, nom_complet 
                    FROM comptes_apprenants 
                    WHERE im_apprenant = :im
                """)
                compte_etudiant = db.execute(compte_query, {"im": im_candidat}).first()
                
                if compte_etudiant and compte_etudiant[0]:
                    email_dest = str(compte_etudiant[0]).strip()
                    nom_final = str(compte_etudiant[1] or nom_demande or im_candidat).strip()
                    background_tasks.add_task(
                        envoyer_email_fin_demande,
                        email_dest,
                        nom_final,
                        im_candidat,
                        type_doc
                    )
            except Exception as mail_lookup_err:
                print(f"⚠️ Recherche e-mail compte apprenant ignorée : {mail_lookup_err}")

        return {"status": "success", "message": f"Statut basculé vers {statut_propre} avec succès !"}

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"❌ Défaillance PUT changer-statut-diplome : {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur d'écriture MySQL : {str(e)}"
        )





