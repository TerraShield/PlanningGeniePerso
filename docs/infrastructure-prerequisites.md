# Prérequis d'infrastructure — déploiement PlanningGénie

Dernière mise à jour : 17 décembre 2026  
Statut : **INFRA_PENDING** — points à confirmer sur l'infrastructure cible. Ce document distingue les prérequis d'environnement des défauts logiciels.

## Architecture retenue

- Un serveur Windows central héberge l'application web, le backend FastAPI, la passerelle .NET et une base SQLite unique.
- Les postes utilisateurs accèdent à l'interface depuis leur navigateur sur le réseau local. Aucun agent, runtime Python ou logiciel PlanningGénie n'est installé ou lancé sur les postes.
- La passerelle .NET est le seul point d'entrée HTTPS exposé. Elle authentifie l'utilisateur par Windows Negotiate et relaie vers FastAPI sur `127.0.0.1:8000`.
- FastAPI vérifie l'assertion d'identité signée par la passerelle et conserve le mécanisme applicatif de sessions, rôles et autorisations.
- SQLite réside sur un disque local NTFS du serveur. Les navigateurs et postes clients n'accèdent jamais directement au fichier.
- Le déploiement est hors ligne : aucune connexion Internet n'est requise pour l'installation ou l'exploitation. Le bundle apporte Python portable, dépendances applicatives et Gateway .NET autonome.
- L'accès par IP privée et port HTTPS reste possible sans DNS dédié. Un nom DNS/hostname peut toutefois être nécessaire pour obtenir Kerberos proprement.

## Points INFRA_PENDING

| Point | Vérification à effectuer sur la cible |
|---|---|
| Windows Server | Version/build supporté, architecture x64 et correctifs requis. |
| Active Directory | Serveur membre du domaine et comptes utilisateurs correctement renseignés dans `agents.login_windows`. |
| Kerberos / SPN | Nom utilisé par les navigateurs, SPN HTTP associé au compte exécutant le Gateway et ticket Kerberos réellement obtenu. |
| NTLM | Vérifier si NTLM est autorisé en repli par la politique de sécurité. Ne pas supposer qu'il est disponible. |
| Navigateurs / GPO | Zone Intranet et autorisation d'authentification intégrée automatique pour l'origine de l'application. |
| HTTPS | Certificat de production, SAN correspondant exactement à l'origine utilisée, chaîne de confiance connue des postes et accès à la clé privée par le compte Gateway. |
| Compte d'exécution | Identité dédiée, droits minimaux et démarrage non interactif autorisé. |
| NTFS | Disque local fixe, espace disponible et permissions effectives sur données, sauvegardes et journaux. |
| DPAPI | Secrets machine provisionnés sur la machine cible ; ne pas recopier aveuglément des secrets DPAPI protégés sur une autre machine. |
| Réseau / pare-feu | Port HTTPS autorisé depuis le LAN ; backend FastAPI limité à la boucle locale et non exposé. |
| Sécurité poste/serveur | Antivirus, EDR, AppLocker ou WDAC ne doivent pas bloquer les exécutables et scripts signés/validés. |
| Exploitation | Autorisation de la tâche de démarrage, politique de sauvegarde, stockage indépendant et restauration vérifiée. |

## IP, DNS et Kerberos

L'absence de DNS dédié n'empêche pas nécessairement l'accès HTTPS par IP privée. En revanche, Kerberos repose normalement sur un nom de service/SPN. Une URL avec adresse IP peut donc empêcher Kerberos ou provoquer un repli vers NTLM selon la configuration Windows et la politique du domaine.

Il ne faut pas imposer un DNS uniquement pour le fonctionnement web. Il faut faire confirmer par l'équipe AD le mode Negotiate effectivement obtenu avec l'origine retenue. Si Kerberos est obligatoire, le nom/SPN devra être fourni et configuré par l'équipe AD.

## Ce qui n'est pas requis sur les postes utilisateurs

- Aucun Python, .NET, agent PowerShell ou service local PlanningGénie.
- Aucun lancement manuel ou installation par utilisateur.
- Aucun accès direct au partage contenant la base SQLite.
- Aucun accès Internet en fonctionnement.
- Aucune tâche planifiée sur les postes.

## Critères d'acceptation infrastructure

1. Un poste du domaine ouvre l'origine HTTPS dans un navigateur et est reconnu sans saisie manuelle d'identifiants (selon les politiques navigateur).
2. Deux utilisateurs distincts obtiennent deux identités applicatives distinctes.
3. Une identité non authentifiée, inconnue ou inactive est refusée.
4. Un en-tête d'identité forgé par le navigateur ne peut pas usurper un utilisateur.
5. Le certificat est approuvé et sa clé privée est accessible uniquement aux identités nécessaires.
6. Le Gateway atteint FastAPI uniquement sur loopback.
7. Le compte d'exécution peut écrire dans les seuls répertoires nécessaires.
8. Le serveur redémarre automatiquement l'application et les journaux permettent le diagnostic.
9. Une sauvegarde SQLite est restaurée avec intégrité vérifiée.

## Interprétation

Ces points sont des dépendances de l'environnement cible, pas des échecs des tests applicatifs locaux. Ils ne doivent être déclarés validés qu'après vérification sur le serveur et les postes du domaine. La qualification logicielle et la qualification infrastructure doivent rester séparées.
