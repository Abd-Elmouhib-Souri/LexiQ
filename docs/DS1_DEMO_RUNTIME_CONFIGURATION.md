# Configuration locale stable de démonstration

## Préparer le profil

Copier `config/demo.env.example` vers `.env.demo.local` à la racine du projet, puis ajuster les chemins locaux. Ce profil est ignoré par Git. La clé Gemini reste dans `.env` ignoré ou dans l'environnement du processus ; elle n'est jamais affichée par le contrôle.

Le profil explicite prime sur les réglages non secrets hérités du terminal. Les chemins relatifs sont résolus par rapport au fichier profil. Utiliser un profil personnalisé pour le poste ; les chemins HF/Paddle doivent pointer vers les modèles déjà présents. Le template vise Windows et utilise USERPROFILE.

La configuration préparée sur le poste d'Achref conserve son stockage DS3 et le cache D42 existants, la clé déjà disponible, le timeout DS1 à 120 s, l'OCR en processus séparé et les trois options expérimentales désactivées. DS2 reste dense=on, rerank=porte, backend=onnx, N=25, maximum trois fenêtres, seuil 0,20 et modèles strictement hors ligne. Les index DS2 restent hors du répertoire du projet.

## Contrôler avant lancement

Depuis la révision qui contient ce module, avec le Python choisi pour la démo :

```powershell
python -m src.orchestrator.demo_runtime --profile .env.demo.local --secrets .env --check
```

`--prepare-directories` crée uniquement les répertoires configurés manquants. Le contrôle vérifie présence des modules, versions DS2 épinglées, corpus chargé, présence des snapshots HF et artifacts ONNX/dense, cohérence de l'index dense avec le corpus lorsqu'il est présent, mode hors ligne, options stables et adresse locale. Aucun modèle n'est téléchargé ou chargé pour inférence ; aucun texte du corpus ni secret n'est imprimé. Un contrôle de présence réussi ne remplace pas une recette d'inférence/latence.

Les résultats ne contiennent qu'une liste blanche de chemins, états, versions et un booléen de présence de clé. Une absence, un index périmé ou une version incompatible refuse le lancement ; aucun repli BM25/mock n'est configuré par cet outil.

## Lancer après résolution des blocages

```powershell
python -m src.orchestrator.demo_runtime --profile .env.demo.local --secrets .env
```

L'adresse reste 127.0.0.1, port 8000 par défaut. Un port occupé provoque un refus, jamais l'arrêt d'un autre serveur. Aucun serveur n'est démarré par `--check`.

Pour le parcours strict, le serveur peut fournir `--server-factory module:function --require-strict`. Cette fabrique de confiance doit retourner un DossierServerRuntime configuré avec les services réels ; aucun endpoint de configuration ni login local n'est ajouté. En contrôle seul, la fabrique n'est pas exécutée et sa validation n'est pas revendiquée. Sans fabrique, le mode documentaire local reste le mode prévu et l'analyse stricte reste bloquée.

## Environnement qualifié sur le poste Windows, 03/12/2026

Le blocage initial Python 3.10 / onnxruntime 1.32.0 est résolu par un environnement **séparé**, sans remplacer l'environnement OCR existant ni modifier le Python système :

- CPython 3.11.14 portable dans `tmp/demo-python`.
- Venv dans `tmp/demo-runtime-env`, avec les versions exactes de `requirements.txt`, `requirements-ocr.txt` et `src/legal_retrieval/requirements-rerank.txt`.
- torch 2.11.0+cpu, transformers 5.10.2, onnxruntime 1.32.0 ; PaddlePaddle 3.3.1, PaddleOCR 3.7.0 ; seule distribution OpenCV : opencv-contrib-python 4.10.0.84.
- `pip check` : aucun conflit. Préflight : `ready_for_start=true`, aucun blocage de configuration.
- Corpus : 57 sources / 3 743 articles. Index dense validé contre son empreinte.
- Modèles publics téléchargés aux révisions officielles épinglées, puis exécution DS2 hors ligne. Aucun document envoyé pendant la préparation des modèles.
- Index dense (384 dimensions, 5,48 Mio) et ONNX INT8 (388 Mio) hors Git, dans le cache utilisateur. Les snapshots HF sont également hors Git.

Les quatre threads CPU du profil sont une configuration de ce poste, à adapter aux autres machines. Les clés, modèles, venvs, caches et réponses documentaires ne font pas partie de cette PR.

Pour reproduire l'installation, choisir un Python 3.11 Windows 64 bits, créer un venv isolé et installer les trois fichiers de dépendances ci-dessus. Charger ensuite le même profil avant les outils officiels DS2 : `src.legal_retrieval.tools.build_dense_index --batch-size 8` et `src.legal_retrieval.tools.export_reranker_onnx`. Les snapshots épinglés doivent être préparés avant le passage hors ligne ; le lanceur ne les télécharge jamais lui-même.

## Qualification locale de la révision commune

Révision assemblée localement : `9ef49e68ddfde0b26c5eba551e16d0e4deae12f2` (PR #142 + #143 + configuration #144 à 0841509). Ce résultat ne constitue pas une fusion dans main.

- Tests DS2, DS3 et six suites ciblées DS1 : **2 081 réussis, 4 ignorés, 1 xfail attendu, 4 avertissements**, en 225,72 s. Cette campagne utilise des doubles explicites pour les services externes et ne constitue pas une recette authentifiée.
- Benchmark DS2 réel hors ligne : 29 questions complètes, Recall@10 = 94,12 % sur 17 questions cœur, MRR = 0,7196, abstention 8/8 sur le lot hors périmètre ; aucune régression contre le rapport DS2 de référence. Moyenne 1,40 s, P95 2,76 s ; démarrage froid 12,81 s. Quatorze entrées incomplètes du golden restent exclues ; l'applicabilité temporelle n'est pas mesurée (n=0).
- OCR réel seul : 19 lignes de la fiche fictive, 42,57 s au premier passage dans cet environnement.
- Web DS3 LIVE, OCR et Gemini réels : contrat Karim complet en 76,52 s, fiche complète en 37,30 s lors d'extractions simultanées. Salaire 641,013, régime 42 h et champs attendus contrôlés. Échelon absent de la fiche conservé null ; primes 36,000 et 20,000. Aucun champ ni prime confirmé automatiquement.
- Web DS5 réel : prime de transport 92,800 TND/mois pour la requête explicite execution_et_maitrise ; PDF cité disponible par le serveur (HTTP 200, en-tête PDF vérifié).

Les preuves locales hors Git sont dans `output/demo_runtime_2026_12_03/` : préflight, versions installées, benchmark, réponses de test et vérification du PDF. Le préflight initial bloqué dans `output/demo_configuration_2026_12_03/` est historique, pas l'état courant.

## Limites encore ouvertes

Une nouvelle question sur les amendes radar, absente du golden, renvoie des articles de conventions sans rapport avec le Code de la route via DS2 et via une requête juridique explicite au web. Le phénomène est reproduit avec le reranker PyTorch **et** ONNX au seuil officiel 0,20. Le succès 8/8 du benchmark ne doit donc pas être présenté comme une garantie générale d'abstention. Aucun seuil ou corpus n'a été modifié pour masquer ce cas ; une revue DS2 est nécessaire.

Le fournisseur strict DS4 multi-documents n'est toujours pas configuré. La lecture documentaire locale fonctionne, mais les confirmations restent manuelles et locales ; aucune session authentifiée, autorisation externe ou projection multi-documents S7/S8 n'est simulée comme réelle. Ce raccordement exige les composants collectifs restants et sa propre recette.

## Validation du code de configuration

Après la revue Hadil : **67 tests configuration/web réussis** (23 préflight + 44 web), aucun échec ; contrôle réel du profil local prêt, aucune erreur ruff sur le lanceur. Les nouveaux tests couvrent OCR_TABLEAUX hérité du shell et les chemins DS3 dans `config/tmp/` ou dans le checkout principal d'un worktree.

Les **quatre** options, dont `DS3_OCR_TABLEAUX` (D119), sont explicitement désactivées et contrôlées. Le profil fixe `GEMINI_MODEL=gemini-3.5-flash`. Le stockage et le cache DS3 doivent être **hors du projet**, même si le profil est copié dans `config/` : sinon le préflight refuse avec `DS3_STORAGE_INSIDE_PROJECT:<variable>`. Il protège également le checkout principal quand le code tourne dans un worktree. Le template utilise `${USERPROFILE}/.cache/9anoun-demo/ds3/`.

Sur le poste local, 5 fichiers de stockage et 15 fichiers de cache ont été copiés vers ces nouveaux emplacements ; les originaux sont conservés. Le profil local a été actualisé, préflight prêt. Le serveur déjà démarré conserve ses anciens chemins jusqu'au prochain lancement : cette migration ne détruit pas les revues en mémoire et ne redémarre pas automatiquement le serveur.

17 tests du préflight et 44 tests web existants : 61 réussis lors de la livraison initiale. Les tests de configuration utilisent des artifacts et versions simulés, sans appels modèles/API. ruff sur le module : aucune erreur. Le lancement explicite est autorisé uniquement après préflight ; aucun autre serveur n'est arrêté.
