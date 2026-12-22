# SPORTEL

Coach de course à pied privé pour Windows 10/11. Il lit ta montre Garmin, adapte ton programme chaque semaine à tes courses, ton sommeil et ta récupération, et peut s'appuyer sur un coach IA gratuit qui tourne sur ton PC.

## Installer

1. Télécharge [SPORTEL-Installer.exe](https://github.com/vinc-bou/sportel/releases/download/v2.4.1/SPORTEL-Installer.exe) sur ton PC Windows 10 ou 11.
2. Double-clique sur le fichier téléchargé et garde la fenêtre d'installation ouverte. Python et les dépendances nécessaires s'installent automatiquement avec une connexion Internet.
3. Réponds `O` pour installer le coach IA local (facultatif, 3 à 6 Go), ou `N` pour continuer sans lui.
4. SPORTEL s'ouvre dans ton navigateur. Crée ton compte local, puis clique sur « Connecter Garmin ».

L'installateur remplace les fichiers du programme et conserve les comptes, la session Garmin et l'historique déjà présents sur ce PC. Il n'est pas signé numériquement : Windows ou le navigateur peuvent afficher un avertissement de provenance. Le [ZIP](https://github.com/vinc-bou/sportel/releases/latest/download/SPORTEL-Installation.zip) reste disponible si tu préfères l'installation manuelle.

## Confidentialité

Tout reste sur ton PC : serveur local (127.0.0.1), données chiffrées par Windows, IA locale via [Ollama](https://ollama.com). Le mot de passe Garmin n'est jamais enregistré. Le connecteur Garmin est communautaire et non affilié à Garmin. SPORTEL n'est pas un avis médical.
