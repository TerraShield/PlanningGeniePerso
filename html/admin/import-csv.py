@app.post("/api/admin/agents/import-csv")
async def import_agents_csv(
    file: UploadFile = File(...),
    agent: dict = Depends(get_current_agent),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Veuillez sélectionner un fichier .csv.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Le fichier CSV est vide.")

    text = raw_bytes.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    sample = "\n".join(lines[:10])
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="En-têtes CSV introuvables.")

    normalized_headers = {_norm_key(h) for h in reader.fieldnames if h}
    has_login = any(h in normalized_headers for h in ("login_windows", "login"))
    has_nom = "nom" in normalized_headers
    has_prenom = "prenom" in normalized_headers
    if not (has_login and has_nom and has_prenom):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Colonnes obligatoires manquantes (trouvées : {list(reader.fieldnames)}). "
                "Attendues : login_windows, nom, prenom."
            ),
        )

    created = 0
    updated = 0
    created_sections: list[str] = []
    created_roles: list[str] = []
    errors: list[str] = []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with db_manager.connect() as conn:
        _verifier_acces_admin(agent)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # Colonnes disponibles dans la table `roles` pour insertion dynamique sûre
        role_cols = {
            r["name"] if isinstance(r, sqlite3.Row) else r[1]
            for r in cur.execute("PRAGMA table_info(roles);").fetchall()
        }

        roles_map: dict[str, int] = {}
        valid_role_ids: set[int] = set()
        for r in cur.execute("SELECT id_role, code_role, libelle FROM roles").fetchall():
            rid = int(r["id_role"])
            valid_role_ids.add(rid)
            if r["code_role"]:
                roles_map[_norm_key(r["code_role"])] = rid
            if r["libelle"]:
                roles_map[_norm_key(r["libelle"])] = rid

        default_role_id = roles_map.get("agent") or (next(iter(valid_role_ids)) if valid_role_ids else None)

        # Colonnes disponibles dans la table `services` pour insertion dynamique sûre
        service_cols = {
            r["name"] if isinstance(r, sqlite3.Row) else r[1]
            for r in cur.execute("PRAGMA table_info(services);").fetchall()
        }

        services_map: dict[str, int] = {}
        valid_service_ids: set[int] = set()
        for s in cur.execute("SELECT id_service, code_section FROM services").fetchall():
            sid = int(s["id_service"])
            valid_service_ids.add(sid)
            if s["code_section"]:
                services_map[_norm_key(s["code_section"])] = sid

        all_agents = cur.execute(
            "SELECT id_agent, matricule, login_windows, nom, prenom FROM agents"
        ).fetchall()
        n1_map: dict[str, int] = {}
        valid_agent_ids: set[int] = set()
        for ag in all_agents:
            aid = int(ag["id_agent"])
            valid_agent_ids.add(aid)
            if ag["login_windows"]:
                n1_map[_norm_key(ag["login_windows"])] = aid
            if ag["matricule"]:
                n1_map[_norm_key(ag["matricule"])] = aid
            np = _norm_key(f"{ag['nom'] or ''} {ag['prenom'] or ''}")
            pn = _norm_key(f"{ag['prenom'] or ''} {ag['nom'] or ''}")
            if np:
                n1_map[np] = aid
            if pn and pn not in n1_map:
                n1_map[pn] = aid

        def _get_or_create_role(raw_val: str) -> Optional[int]:
            cleaned = " ".join((raw_val or "").strip().split())
            if not cleaned:
                return default_role_id
            key = _norm_key(cleaned)
            if key in roles_map:
                return roles_map[key]
            if cleaned.isdigit() and int(cleaned) in valid_role_ids:
                return int(cleaned)

            code_val = cleaned.upper().replace(" ", "_")
            insert_cols = ["code_role"]
            insert_vals: list[object] = [code_val]
            if "libelle" in role_cols:
                insert_cols.append("libelle")
                insert_vals.append(cleaned)
            if "actif" in role_cols:
                insert_cols.append("actif")
                insert_vals.append(1)

            placeholders = ", ".join("?" for _ in insert_cols)
            cur.execute(
                f"INSERT INTO roles ({', '.join(insert_cols)}) VALUES ({placeholders})",
                insert_vals,
            )
            new_rid = int(cur.lastrowid)
            valid_role_ids.add(new_rid)
            roles_map[key] = new_rid
            roles_map[_norm_key(code_val)] = new_rid
            created_roles.append(cleaned)
            return new_rid

        def _get_or_create_service(raw_val: str) -> Optional[int]:
            cleaned = " ".join((raw_val or "").strip().split())
            if not cleaned:
                return None
            key = _norm_key(cleaned)
            if key in services_map:
                return services_map[key]
            if cleaned.isdigit() and int(cleaned) in valid_service_ids:
                return int(cleaned)

            code_sec = cleaned.upper()
            insert_cols = ["code_section"]
            insert_vals: list[object] = [code_sec]
            if "nom_service" in service_cols:
                insert_cols.append("nom_service")
                insert_vals.append(cleaned)
            elif "libelle" in service_cols:
                insert_cols.append("libelle")
                insert_vals.append(cleaned)
            if "actif" in service_cols:
                insert_cols.append("actif")
                insert_vals.append(1)

            placeholders = ", ".join("?" for _ in insert_cols)
            cur.execute(
                f"INSERT INTO services ({', '.join(insert_cols)}) VALUES ({placeholders})",
                insert_vals,
            )
            new_sid = int(cur.lastrowid)
            valid_service_ids.add(new_sid)
            services_map[key] = new_sid
            services_map[_norm_key(code_sec)] = new_sid
            created_sections.append(code_sec)
            return new_sid

        def _get_or_create_n1(raw_val: str, fallback_role_id: Optional[int], fallback_service_id: Optional[int]) -> Optional[int]:
            cleaned = " ".join((raw_val or "").strip().split())
            if not cleaned:
                return None
            key = _norm_key(cleaned)
            if key in n1_map:
                return n1_map[key]
            if cleaned.isdigit() and int(cleaned) in valid_agent_ids:
                return int(cleaned)

            # Création automatique d'un agent référent s'il n'existe pas encore
            parts = cleaned.split()
            if "." in cleaned and " " not in cleaned:
                login_n1 = cleaned.lower()
                prenom_n1 = cleaned.split(".")[0].capitalize()
                nom_n1 = cleaned.split(".")[-1].upper()
            elif len(parts) >= 2:
                nom_n1 = parts[0].upper()
                prenom_n1 = " ".join(parts[1:]).title()
                login_n1 = f"{prenom_n1[0].lower()}.{nom_n1.lower().replace(' ', '')}"
            else:
                nom_n1 = cleaned.upper()
                prenom_n1 = "N+1"
                login_n1 = cleaned.lower().replace(" ", ".")

            # Évite toute collision sur login_windows
            base_login = login_n1
            suffix = 1
            while _norm_key(login_n1) in n1_map:
                suffix += 1
                login_n1 = f"{base_login}{suffix}"

            cur.execute(
                """
                INSERT INTO agents (
                    matricule, login_windows, nom, prenom, email,
                    id_role, id_service, id_responsable_n1, actif, date_import
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 1, ?)
                """,
                (
                    None,
                    login_n1,
                    nom_n1,
                    prenom_n1,
                    None,
                    fallback_role_id,
                    fallback_service_id,
                    now_str,
                ),
            )
            new_n1_id = int(cur.lastrowid)
            valid_agent_ids.add(new_n1_id)
            n1_map[key] = new_n1_id
            n1_map[_norm_key(login_n1)] = new_n1_id
            n1_map[_norm_key(f"{nom_n1} {prenom_n1}")] = new_n1_id
            n1_map[_norm_key(f"{prenom_n1} {nom_n1}")] = new_n1_id
            return new_n1_id

        for idx, raw_row in enumerate(reader, start=2):
            row = {
                _norm_key(k): (v or "").strip()
                for k, v in raw_row.items()
                if k is not None
            }
            if not any(row.values()):
                continue

            login_win = row.get("login_windows") or row.get("login") or ""
            nom = row.get("nom") or ""
            prenom = row.get("prenom") or ""
            matricule = row.get("matricule") or None
            email = row.get("email") or None

            if not login_win or not nom or not prenom:
                errors.append(f"Ligne {idx} : login_windows, nom et prenom sont obligatoires.")
                continue

            role_raw = (
                row.get("code_role")
                or row.get("role")
                or row.get("profil")
                or row.get("id_role")
                or ""
            )
            id_role = _get_or_create_role(role_raw)

            section_raw = (
                row.get("code_section")
                or row.get("section")
                or row.get("service")
                or row.get("id_service")
                or ""
            )
            id_service = _get_or_create_service(section_raw)

            n1_raw = (
                row.get("responsable_n1")
                or row.get("superieur_n1")
                or row.get("n1")
                or row.get("id_responsable_n1")
                or ""
            )
            id_n1 = _get_or_create_n1(n1_raw, id_role, id_service)

            actif_raw = _norm_key(row.get("actif") or "1")
            actif = 0 if actif_raw in {"0", "false", "non", "inactif"} else 1

            existing = cur.execute(
                "SELECT id_agent FROM agents WHERE LOWER(login_windows) = LOWER(?)",
                (login_win,),
            ).fetchone()

            if existing:
                cur.execute(
                    """
                    UPDATE agents
                    SET matricule = COALESCE(?, matricule),
                        nom = ?,
                        prenom = ?,
                        email = COALESCE(?, email),
                        id_role = COALESCE(?, id_role),
                        id_service = ?,
                        id_responsable_n1 = ?,
                        actif = ?
                    WHERE id_agent = ?
                    """,
                    (
                        matricule,
                        nom,
                        prenom,
                        email,
                        id_role,
                        id_service,
                        id_n1,
                        actif,
                        existing["id_agent"],
                    ),
                )
                updated += 1
            else:
                cur.execute(
                    """
                    INSERT INTO agents (
                        matricule, login_windows, nom, prenom, email,
                        id_role, id_service, id_responsable_n1, actif, date_import
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        matricule,
                        login_win,
                        nom,
                        prenom,
                        email,
                        id_role,
                        id_service,
                        id_n1,
                        actif,
                        now_str,
                    ),
                )
                new_id = cur.lastrowid
                if new_id:
                    aid_int = int(new_id)
                    valid_agent_ids.add(aid_int)
                    n1_map[_norm_key(login_win)] = aid_int
                    if matricule:
                        n1_map[_norm_key(matricule)] = aid_int
                    n1_map[_norm_key(f"{nom} {prenom}")] = aid_int
                    n1_map[_norm_key(f"{prenom} {nom}")] = aid_int
                created += 1

        _log_audit(
            cur,
            id_auteur=agent["id_agent"],
            type_action="IMPORT_CSV",
            cible_table="agents",
            id_enregistrement_cible=None,
            anciennes_valeurs=None,
            nouvelles_valeurs={
                "created": created,
                "updated": updated,
                "created_sections": created_sections,
                "created_roles": created_roles,
                "errors_count": len(errors),
            },
            details=(
                f"Import CSV agents ({file.filename}) : +{created}, maj={updated}, "
                f"sections_crees={created_sections}, roles_crees={created_roles}, erreurs={len(errors)}"
            ),
        )
        conn.commit()

    return {
        "status": "ok",
        "created": created,
        "updated": updated,
        "created_sections": created_sections,
        "created_roles": created_roles,
        "errors": errors,
    }