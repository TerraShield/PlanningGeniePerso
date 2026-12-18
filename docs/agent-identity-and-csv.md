# Identité des agents et import CSV

Dernière mise à jour : 18 décembre 2026

## Rôle de l'import CSV

L'import CSV de l'espace Admin crée ou met à jour les fiches métier dans la table \`agents\`. Il associe notamment un identifiant Windows à un nom, un prénom, un matricule, une adresse e-mail, un rôle, un service, un grade et un responsable N+1.

**L'import ne crée pas de compte Active Directory et ne crée aucun mot de passe PlanningGénie.** Le compte Windows doit être créé et activé séparément par l'équipe qui administre le domaine.

## Colonnes prises en charge

Les en-têtes sont normalisés (accents, casse et séparateurs) et le séparateur point-virgule ou virgule est détecté.

| Colonne | Obligatoire | Signification |
|---|---:|---|
| \`login_windows\` (ou \`login\`) | Oui | Identifiant Windows utilisé pour retrouver l'agent à la connexion |
| \`nom\` | Oui | Nom de famille |
| \`prenom\` | Oui | Prénom |
| \`matricule\` | Non | Matricule métier |
| \`email\` | Non | Adresse e-mail |
| \`grade\` / \`code_grade\` | Non | Grade déjà référencé dans la base |
| \`code_role\` / \`role\` / \`profil\` | Non | Rôle déjà référencé ; à défaut, le rôle Agent par défaut est appliqué à une nouvelle fiche |
| \`service\` / \`code_section\` / \`section\` | Non | Service ou section déjà référencé |
| \`responsable_n1\` / \`superieur_n1\` / \`n1\` | Non | Responsable existant, identifié par login, matricule ou nom/prénom |
| \`actif\` | Non | État du compte ; les valeurs \`0\`, \`false\`, \`non\` et \`inactif\` désactivent la fiche |

Le login importé est stocké dans \`agents.login_windows\`. Il doit correspondre au nom de compte transmis par l'authentification Windows, après normalisation. Exemple : si le principal Windows est \`ENTREPRISE\\j.dupont\`, le CSV peut contenir \`j.dupont\`. Il faut valider le format exact du nom retourné par Negotiate sur le domaine cible avant l'import en production.

## Contrôles et transaction

L'endpoint \`POST /api/admin/agents/import-csv\` est protégé par la session PlanningGénie et le contrôle de rôle Admin. Le traitement :

1. accepte jusqu'à 20 fichiers CSV par envoi ;
2. limite chaque fichier à 5 Mio et le total à 50 Mio ;
3. vérifie l'encodage UTF-8, les en-têtes et les lignes ;
4. détecte les doublons de login dans les fichiers soumis ;
5. résout les références rôle, service, grade et responsable N+1 ;
6. prépare toutes les lignes avant écriture ;
7. applique les créations et mises à jour dans une transaction SQLite immédiate ;
8. écrit une entrée d'audit \`IMPORT_CSV\`.

Si une ligne est invalide ou si une contrainte d'unicité échoue, l'import est annulé : il n'applique pas une partie des fichiers. Les lignes en erreur sont signalées avec le fichier et le numéro de ligne.

Lorsqu'un login existe déjà, la fiche est mise à jour. Lorsqu'il n'existe pas, une nouvelle fiche est créée ; le rôle Agent par défaut est utilisé si aucun rôle n'est fourni. Le champ \`actif\` vide conserve l'état existant lors d'une mise à jour et active la nouvelle fiche par défaut.

## Connexion de l'agent après import

En production, le parcours d'authentification est indépendant de l'import :

1. L'agent se connecte à Windows avec son compte professionnel.
2. Le navigateur accède à l'application via HTTPS.
3. La Gateway .NET authentifie le principal Windows avec Negotiate.
4. Pour la demande initiale de connexion PlanningGénie, la Gateway signe le login authentifié avec HMAC-SHA256 et transmet l'assertion à FastAPI.
5. FastAPI valide l'assertion et recherche un agent actif dont \`login_windows\` correspond au login normalisé.
6. Si l'agent est absent ou inactif, l'accès est refusé (403). Si l'identité Windows n'a pas été authentifiée ou si l'assertion est invalide, la connexion est refusée.
7. Si la fiche est active, FastAPI crée une session applicative. Le rôle et les permissions sont ensuite chargés depuis SQLite.

Le navigateur ne peut pas choisir librement le login, le rôle ou les permissions. La Gateway retire les en-têtes d'identité fournis par le client et ne génère l'assertion qu'après authentification du principal Windows.

## Responsabilités

| Acteur | Responsabilité |
|---|---|
| Administrateur Active Directory / informatique | Créer, activer, désactiver et gérer le compte Windows |
| Administrateur PlanningGénie | Importer et maintenir la fiche agent, son login Windows, son rôle et son statut |
| Gateway | Authentifier le principal Windows et signer l'identité transmise au backend |
| FastAPI | Vérifier l'assertion, retrouver la fiche active, créer la session et appliquer les autorisations métier |

## Limites de qualification

Le code d'import et le parcours d'identité sont présents dans le dépôt. Le bundle local a été validé sur une VM, mais cela ne valide pas la négociation Windows réelle. Avant production, il faut notamment vérifier le nom exact du principal fourni par Negotiate, le SPN HTTP, Kerberos/NTLM, les politiques de navigateur, les comptes du domaine et les refus depuis plusieurs postes. Ne jamais utiliser les identités de développement comme comptes de production.
