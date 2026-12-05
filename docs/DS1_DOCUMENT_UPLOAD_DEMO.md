# Téléversement local pour tester DS3 et OCR

Dans la carte société : choisir un PDF, PNG ou JPEG puis « Importer et analyser ». La pièce reçoit un identifiant et un nom serveur ; elle apparaît dans la carte et utilise le parcours existant de revue/confirmation. Les octets identiques dans le même périmètre réutilisent le document existant. Pour un TIMEOUT DS3 réessayable, la page attend et vérifie automatiquement toutes les huit secondes, sur la même requête documentaire, jusqu'au résultat final ou à la borne de seize minutes. Aucun refus ni incident interne n'est relancé automatiquement. « Arrêter l'attente » interrompt l'attente du navigateur, pas un OCR déjà lancé côté serveur ; une reprise manuelle reste possible.

Limites : 10 Mo par fichier, 20 documents par processus, PDF non protégé de 1 à 20 pages, images PNG/JPEG valides de 25 millions de pixels maximum. Les métadonnées sont en mémoire ; les fichiers restent dans DS3_STORAGE_ROOT. Après redémarrage, les pièces téléversées ne sont plus listées. Aucun chemin client, origine de confirmation ou mapping salarial n'est accepté depuis le fichier. La carte choisie n'authentifie pas le nom du salarié extrait.

Cette fonctionnalité concerne la démonstration locale à identité fictive, pas un service public d'upload. Le scénario juridique fixe historique a été retiré de la page principale ; son backend et ses tests restent distincts. Le panneau Mon dossier organise les pièces et leur type déclaré sans synthèse juridique commune. Utiliser des documents fictifs. Aucun contrat DS3/DS4/DS5 modifié. Les citations de corpus proposent désormais l'ouverture d'un PDF existant sous data/raw/pdf à la page référencée ; les chemins arbitraires et sorties du répertoire sont refusés.

DS3_HANDLER_MODE=live et DS3_STORAGE_ROOT doivent être configurés côté serveur ; pour les images/scans, installer PaddleOCR dans l'interpréteur réellement lancé et définir DS3_CACHE_DIR. Le cache ne garantit pas la disponibilité Gemini. L'attente automatique n'invente aucun champ ni résultat partiel ; les champs non admissibles restent bloqués par les règles existantes. Les tests automatisés ci-dessous ne sont pas une nouvelle mesure de qualité OCR.

Qualification : 41 tests upload et interface existante réussis, aucun échec (4,66 s). Test HTTP local réel : page 200, upload PNG fictif 201, pièce retrouvée dans /api/cards. Aucun appel OCR/Gemini sur cette image blanche de test. git diff --check réussi. Base initiale : D43 ada9f85 (historique). Rebase sans conflit sur main cdbf48e le 30 novembre ; aucun fichier DS3/D43 dans le diff. Qualification après rebase : 53 tests ciblés et 391 tests DS1 réussis, aucun échec (7,59 s).

Qualification de stabilisation du 30 novembre sur le code `217e2b9` : **415 tests DS1 réussis, aucun échec**, en **10,88 s** (`python -X utf8 -m pytest -q src/orchestrator/tests --tb=short`). Ce total couvre les ajouts ultérieurs de dossier, attente et source PDF ; il ne s'additionne pas aux résultats précédents et n'est pas une suite globale de production. Bilan JUnit local : output/demo_readiness_2026_11_30/ds1_tests.xml. Guide actualisé sans nouveau changement fonctionnel.

Pour la répétition : une fiche fictive unique, lecture/citations puis confirmation manuelle, comparaison salaire et rapport DS5. Vérifier le salaire 641,013, le régime 42 et le SMIG non vérifiable ; ne pas annoncer conformité juridique. Le scan reste complémentaire, préparé avant le passage et signalé comme provenant du cache s'il l'utilise. Ne pas téléverser les planches d'aperçu regroupant plusieurs fiches. Prévoir une capture réelle de secours et conserver les revues #89/#100/V9 séparées de cette démonstration.

## Préparation OCR retenue avec Wiem

Dans son retour du 30 novembre, Wiem indique qu'aucune PR OCR ne reste à intégrer de son côté et confirme sa disponibilité le jeudi 3 décembre à 10 h. Il s'agit de son état déclaré ; cette note ne constitue pas un nouvel audit de toutes les PR. La disponibilité des autres membres reste à confirmer.

Pour la stabilité, conserver `DS3_OCR_CHIFFRES_FT` désactivée dans l'environnement effectif du serveur. Ne pas activer cette option implicitement lors de la préparation des scans. Vérifier la configuration au lancement, y compris les valeurs héritées du processus et du fichier `.env`, sans afficher de secrets.

Avant la soutenance, sur le poste et la révision réellement utilisés :

1. Vérifier PaddleOCR, `DS3_STORAGE_ROOT` et `DS3_CACHE_DIR`, ainsi que l'accès au service Gemini.
2. Analyser chaque scan fictif sélectionné jusqu'à la fin effective de la lecture. Un simple téléversement ne constitue pas une préparation du cache ; un TIMEOUT réessayable signifie qu'il faut encore attendre.
3. Relire les mêmes documents dans le même périmètre serveur, sans recréer leurs références, puis vérifier le résultat DS3, les citations et l'admissibilité des champs. Ne pas supprimer le cache entre préparation et démonstration.
4. Confirmer manuellement les faits admissibles et vérifier le parcours DS5. Un cache OCR prêt ne remplace ni cette revue ni les confirmations de session.
5. Conserver le PDF natif comme scénario principal et des captures de secours. Si la lecture ne termine pas ou si les valeurs ne sont pas fiables, ne pas présenter le scan comme un parcours validé.

Les temps communiqués par Wiem (environ 27 secondes par page sur CPU et 8,5 secondes de chargement des modèles) sont attribués à son environnement. Ce ne sont pas des mesures du poste de démonstration ni une garantie de temps total : le cache D42 concerne la lecture OCR, tandis que l'analyse Gemini peut encore prendre du temps ou échouer. Cette mise à jour est documentaire ; aucune nouvelle extraction, mesure OCR ou configuration effective n'est revendiquée.
