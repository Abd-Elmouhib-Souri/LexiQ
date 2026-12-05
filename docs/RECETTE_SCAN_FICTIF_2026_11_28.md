# Recette du scan fictif fourni par Wiem — 28 novembre 2026

## Résultat

Le PDF image seule (une page, zéro caractère natif) et le JPEG reçu sous le nom `fihce.txt` ont suivi le parcours D42 : TIMEOUT réessayable → nouvelles tentatives explicites scriptées → revue → confirmation. Les fichiers originaux n'ont pas été modifiés. Le JPEG a uniquement été copié sous une extension .jpg dans le stockage isolé.

Les cinq montants structurés sont exacts et cités page 1 : base **500,000**, transport **56,000**, présence **36,000**, brut **592,000**, CNSS **54,000 TND**. Aucun montant différent des valeurs attendues n'a été observé.

Les 14 champs attendus du contrat (incluant les deux bornes de période) sont conformes : Ahmed Ben Salah, mars 2026, entrée 01/09/2019, ancienneté imprimée 6 ans 6 mois, catégorie 3, échelon 2, ouvrier qualifie, permanent, mensuel, régime 48 et les trois montants. Les deux lignes de primes sont conformes. La devise des champs monétaires est TND.

La sous-catégorie absente reste null et sa confirmation est refusée. Les valeurs présentes de cette page ont toutes une confiance supérieure à 0,90 : ce document ne fournit donc pas un cas naturel de faible confiance. Le blocage sous 0,90 est vérifié séparément par les tests DS1 existants, avec confiance contrôlée ; aucune confiance réelle n'a été modifiée pendant la recette.

Le net **538,000** figure dans les lignes OCR, mais le contrat structuré DS3 actuel n'expose pas de champ net à payer. Il ne faut donc pas annoncer 17 champs structurés validés ni un calcul de net. L'ancienne CNSS imprimée est conservée sans correction de taux.

## Incident Windows identifié et corrigé

Sur cette installation Windows/Python 3.10, le sous-processus OCR redirigé utilise cp1252. La CLI imprime des avertissements Unicode avant de produire son JSON ; le caractère U+26A0 n'est pas encodable et le processus échoue. Le cache marque alors un échec : le PDF sans texte et l'image ne produisent aucune extraction.

Le diagnostic d'encodage reproduit le UnicodeEncodeError. La lecture OCR directe avec UTF-8 réussit. Le correctif ajoute `-X utf8` à la commande du sous-processus, sans changer lecteur, modèle, contrat, confiance ou règles de sélection. Un nouveau test échoue avant la correction et réussit après, en imposant PYTHONUTF8=0. Le PDF a ensuite été rejoué avec cache vide et PYTHONUTF8=0 : le correctif seul permet le parcours complet.

Un conflit DLL PyTorch hérité de l'environnement système a également été écarté en utilisant un environnement virtuel entièrement isolé. Aucun package du Python système et aucun référentiel métier n'ont été modifiés.

## Temps observés et limites

| Essai | TIMEOUT avant revue | Délai total observé | Résultat |
|---|---:|---:|---|
| pdf | 8 | 50.53 s | confirmation réussie |
| jpg | 6 | 42.41 s | confirmation réussie |
| pdf_correctif | 7 | 46.02 s | confirmation réussie |

Ces délais incluent chargement des modèles, lecture OCR, appel Gemini et interrogation toutes les cinq secondes. Les fichiers des modèles étaient déjà téléchargés. Ce sont des observations sur une seule page, pas un benchmark P95 ni une garantie de performance. Aucun résultat partiel n'a été exposé pendant les TIMEOUT.

Les confirmations sont scriptées pour cette pièce fictive ; aucune validation métier ou juridique humaine n'est revendiquée. Aucun module DS2/DS4/DS5 n'a été appelé. La navigation visuelle complète dans le navigateur n'a pas été testée ; la revue et la confirmation ont été exercées via les fonctions réelles DS1.

## Validation du correctif

- Cache OCR, tests DS3 et parcours de dossier DS1 : **478 réussis, 3 ignorés**.
- Tests de l'application web DS1, dont nulls et confiance sous 0,90 : **32 réussis**.
- Le nouveau test de non-régression reproduit l'échec avant correction, puis passe avec celle-ci.
- OCR Paddle et Gemini réels dans les trois recettes documentées ; tests automatisés avec services simulés sauf lancement d'un petit processus Python pour l'encodage.

Les empreintes des entrées, les versions de l'environnement, les premières réponses TIMEOUT, les réponses finales et les confirmations sont dans [le dossier de preuves](scan_fictif_2026_11_28/manifest.json). La correction DS3 doit être relue par Wiem/Hadil avant intégration ; le PDF natif reste le scénario principal de démonstration.
