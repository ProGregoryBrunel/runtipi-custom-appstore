# Nod

Nod est un agent IA personnel expérimental développé par n8n Labs. Cette version est auto-hébergée sur votre serveur, indépendamment de n8n et de Hermes.

## Fonctionnalités

- Interface web pour interagir avec l'agent et configurer ses accès.
- Espace de travail dédié pour manipuler des fichiers et exécuter des commandes.
- Navigateur isolé pour les tâches web.
- Base de données PostgreSQL dédiée et coffre de secrets.

L'intégration utilise six services Docker et des répertoires persistants privés. L'accès HTTPS passe par le reverse proxy Runtipi.

## État de l'intégration

**Installation de recette uniquement.** Ne pas installer sur un serveur non préparé. Les services du catalogue sont désactivés par défaut. L'installation nécessite la surcharge Compose temporaire de recette, les répertoires privés et la validation du Compose généré avant activation des services réels.

Ne pas activer manuellement le profil Docker ni utiliser les boutons standard de sauvegarde, restauration ou mise à jour avant validation du cycle de vie natif. La publication automatique reste désactivée.

## Version et validation

- Version : 0.1.0, révision [cccefbd](https://github.com/n8n-io/nod/tree/cccefbd5f0b756a5d37640f5bb79c539aeaad4ee).
- [Construction et tests officiels](https://github.com/ProGregoryBrunel/runtipi-custom-appstore/actions/runs/46441769246).
- [Qualification et publication des images Docker](https://github.com/ProGregoryBrunel/runtipi-custom-appstore/actions/runs/46450368415/attempts/2).

Les images ont été validées en CI. Les sauvegardes et restaurations natives de Runtipi restent à tester sur le serveur.

## Sécurité

Conserver le jeton d'authentification, la clé de chiffrement et le mot de passe PostgreSQL dans un gestionnaire de mots de passe. Ne jamais publier ces secrets dans GitHub.

[Documentation officielle](https://nod.n8n.io/) · [Code source](https://github.com/n8n-io/nod)
