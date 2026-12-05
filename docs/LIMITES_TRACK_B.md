# Limites connues de Track B (DS5)

État de `main` au 28/11/2026 (commit `2087ef6`). Pour chaque limite : ce que Track B fait, pourquoi, et la décision
qui la fonde (`docs/DECISIONS.md`). Présentation générale du module : `src/track_b_accounting/README.md`.

## 1. Demandes hors périmètre

| Limite | Effet | Raison | Décision |
|---|---|---|---|
| CNSS, IRPP, salaire net | Refus `HORS_SCOPE` motivé | Aucun texte ni barème dans les sources fournies ; le net dépend de la CNSS et de l'IRPP | D110 |
| Factures, dépenses, ratios financiers | Refus `HORS_SCOPE` motivé | Aucun texte ni donnée comptable fournis à Track B | D110 |
| Heures supplémentaires, congés, indemnités de licenciement | Refus `HORS_SCOPE` (ou `SOURCE_MANQUANTE` si demandé comme prime) | Absents du cahier des charges de Track B ; les conventions en parlent sans grille ni montant à servir | D110 |
| Conversion horaire ↔ mensuel, simulation de hausse | Refus `HORS_SCOPE` | Aucune source ne fixe le nombre d'heures par mois ni une grille future | D110 |
| Conventions-cadres (générale et agricole) | Refus `HORS_SCOPE` qui nomme la convention | Elles ne fixent pas de grille : elles renvoient aux conventions sectorielles (art. 50 et art. 14) | D110 |

Mesure : 48 cas hors périmètre, 48 refus corrects (100 %, seuil 85 %), 0 faux montant.

## 2. Cellules en `SOURCE_MANQUANTE`

241 cellules sur 13 secteurs sont déclarées illisibles, avec page et raison. Elles ne sont jamais remplies par un
calcul ni par une régularité observée : une demande qui les touche reçoit un refus `SOURCE_MANQUANTE` (D48).

| Secteur | Cellules | Raison principale | Décision |
|---|---:|---|---|
| Explosifs et artifices | 86 | Chiffres coupés par le bord droit du scan (pages 43 et 44) | D100 |
| Salines | 59 | 53 chiffres abîmés, non tranchés au zoom à 400 dpi ; 6 lectures concordantes contredites par les contrôles | D101 |
| Électricité et électronique | 32 | 20 sous un trait blanc vertical du scan (colonne du degré 7) ; 9 chiffres abîmés ; 3 lectures contredites par le contrôle de hausse | D97 |
| Gestion des déchets | 13 | Chiffres abîmés à l'impression, illisibles à 400 dpi | D64 |
| Boulangeries | 12 | Chiffres partiellement effacés (défaut d'impression de la colonne du degré 2) | D70 |
| Ports : chargement et déchargement | 11 | Un chiffre non séparé au zoom (par ex. 368.706 ou 368.705) | D96 |
| Confiserie, biscuiterie, chocolaterie | 8 | Dernier ou avant-dernier chiffre abîmé à l'impression | D52 |
| Concessionnaires de matériel agricole | 8 | Chiffres partiellement effacés (colonne 8) | D69 |
| Boissons gazeuses | 6 | Chiffres abîmés, illisibles à 400 dpi | D60 |
| Agences de voyages | 2 | Dernier chiffre abîmé (3 ou 8) | D50 |
| Constructeurs et concessionnaires automobiles | 2 | Lectures différentes, non tranchées au zoom | D79 |
| Cosmétiques et parfums | 1 | Un chiffre manque à l'impression | D54 |
| Fonderie, métallurgie et mécanique | 1 | Lectures différentes (3 ou 5), non tranchées au zoom | D72 |
| **Total** | **241** | | |

Les 41 autres secteurs n'ont aucune cellule en `SOURCE_MANQUANTE`.

## 3. Grilles anciennes et SMIG

- **Effet** : 11 secteurs n'ont que des grilles anciennes (2010 à 2019) : cafés et restaurants, clercs d'avocats,
  cliniques privées, commerce des matériaux, grossistes en médicaments, industrie laitière, jardins d'enfants,
  location de voitures, ports, salles de cinéma, transport routier. Le montant imprimé est servi, et chaque réponse
  de salaire affiche : « montants de la convention en vigueur à la date d'effet de la table utilisée ; le SMIG en
  vigueur à la date demandée peut être supérieur, ce que Track B ne compare pas ».
- **Raison** : aucune grille plus récente n'est fournie ; une comparaison au SMIG n'est pas écrite dans le moteur.
- **Décision** : hypothèse SMIG des vagues 6 et 7 (D84 et suivantes), choix provisoire en attente de l'avis de
  M. Salah. Le rapport de conformité, lui, compare la fiche au SMIG quand le régime est de 40 h ou de 48 h ;
  sinon, la ligne SMIG est non vérifiable (D108).

## 4. Explosifs et artifices : salaire refusé

- **Effet** : toute demande de salaire de base est refusée (`SOURCE_MANQUANTE`), avec un motif qui cite le tableau et
  la page ; les primes sont servies. Les 566 montants lisibles sont transcrits pour la trace seulement.
- **Raison** : les tableaux des pages 43 et 44 sont coupés par le bord droit du scan. La colonne des catégories est
  hors du cadre : aucune ligne ne peut être rattachée à une catégorie, et les premiers degrés sont coupés.
- **Décision** : D100. Un scan complet des deux pages permettrait de servir ce secteur.

## 5. Détection du secteur par DS1

- **Effet** : depuis l'étape C (D30, mise à jour), les 54 secteurs sont inscrits dans la table commune des secteurs
  (`src/shared/sectors/sectors.v0.json`), et DS1 reconnaît **54 secteurs sur 54** quand la question nomme le secteur
  par son libellé français ou arabe de la table (ou, pour les 7 secteurs du vocabulaire D21, par un alias). Contrôle
  fait par le chemin de DS1 (`track_b_prompt`), une question par secteur et par langue : 54 sur 54 en français, 54 sur
  54 en arabe, sans aucune ambiguïté entre secteurs. DS1 transmet aussi les 54 codes quand ils viennent d'une carte de
  dossier ou d'un document.
- **Limite** : les alias des 54 secteurs sont publiés dans le vocabulaire D21 v0.2 (281 alias, repris tels quels dans la table
  commune) : une forme courte comme « hôtel », « pharmacie » ou « agence de voyages » est reconnue. Les 12 règles
  d'ambiguïté de D21 v0.2 s'appliquent : un terme partagé entre plusieurs secteurs, sans secteur nommé, fait demander une
  précision à DS1, et « métallurgie » propose la construction métallique et les fonderies-métallurgie (D72). Un secteur
  nommé explicitement l'emporte sur un terme partagé.
- **Ce qui marche aussi** : Track B sert les 54 secteurs quand le code du secteur est donné dans la requête (contrat
  JSON, ligne de commande, démos, jeu de référence).
- **Décision** : D30 (mise à jour de l'étape C) et D21 v0.2 ; `EN_ATTENTE_DS2` est vide.

## 6. Évolutions du moteur encore ouvertes

Besoins notés mais non décidés. En attendant, la donnée est refusée avec sa citation, ou servie avec une note.

| # | Besoin | Secteur | Source | Effet actuel | Ce que l'évolution débloquerait |
|---|---|---|---|---|---|
| 4 | Écart cumulé dont le premier palier part de la fin d'un dernier degré plus long que la période | Imprimerie | Art. 11 (جديد) 1), p.8 ; grilles pp.22-27 | Refus à partir de 31 ans, article et en-tête cités | 57 cases au-delà de 31 ans |
| 5 | Hausse fixe au dernier degré pour les catégories sans catégorie suivante (15 dinars par mois) | Verre et miroirs | Art. 12 (جديد), p.8 | Refus, texte en note | 6 cases |
| 6 | Degré sans borne haute imprimée au milieu d'une grille (degrés 19 et 20) | Textile | Grilles pp.29-32 ; art. 45, p.15 | Servies par le degré (v1) ; refusées par l'ancienneté à partir de 35 ou 36 ans | 100 cellules par l'ancienneté |
| 7 | Prime réduite par jour d'absence au-delà d'un seuil | Fonderie | Art. 52 (جديد), p.15 | Montant plein servi, réduction en note | 6 montants (9 avec la prime de logement) |
| 8 | Message de refus avant la première table, propre au secteur (avenant et tableau cités) | Conserveries, grossistes, transport, clercs | Avenants et tableaux cités dans D84, D86, D87, D89 | Refus `SOURCE_MANQUANTE` avec le message générique | Un motif précis pour ces 4 secteurs et ceux dont les grilles antérieures manquent |
| 9 | Montant exact dans une série de montants datés | Jardins d'enfants | Art. 46, p.15 (prime pédagogique, rang 6) | Prime refusée en v0 et en v1 (D91) | 3 montants |
| 10 | Opération `smig` pour le SMAG agricole | Convention-cadre agricole | Décret n° 768 de 2022, p.3 | Transcrit dans le référentiel, non servi ; `CONVENTION_CADRE_AGRICOLE` refusée (D110) | Le SMAG journalier et ses 2 primes techniques |
| 11 | Refus d'un seul cas d'une prime (« transport assuré ») | Construction métallique | Art. 51 (جديد) أ et ب, p.16 | 0,560 et 0,160 servis tels qu'imprimés, contradiction en hypothèse (voir la section 10) | Le cas « transport assuré » refusé avec les deux textes cités |
| 12 | Hypothèse affichée au-delà de la date d'effet de la dernière table | Tous | D6 | Dernière table servie sans avertissement (voir la section 9) | Une réponse qui signale que la grille n'est pas confirmée comme applicable |

Besoins réglés : n° 1 (demande par degré, D75), n° 3 (montants à plus de 3 décimales, D76) ; n° 2 (date de fin de
validité d'une prime) refusé par choix (D77).

## 7. Vérification du jeu de référence

- **Effet** : les cas attendus sont lus dans les PDF et vérifiés par DS5 sur les images : les 527 cas du jeu de
  référence et les 12 cas du livrable. Les 48 cas hors périmètre ont des attendus écrits à la main (D110), sans
  vérification sur PDF.
- **Limite** : aucun expert-comptable externe n'a relu le jeu de référence. La personne qui a transcrit les grilles
  est aussi celle qui a lu les attendus : une erreur de lecture reproduite à l'identique ne serait pas vue. Les
  cas d'interprétation (certitude I) mesurent la conformité aux décisions de DS5, pas leur justesse juridique.
- **Ce qui réduit ce risque** : double lecture, zoom à 400 dpi, contrôle de hausse entre dates et contrôle de
  croissance sur toutes les grilles (voir le README de Track B).

## 8. SMIG : un seul texte fourni

- **Effet** : le SMIG servi est celui du décret n° 769 de 2022 (en vigueur au 1er octobre 2022), à toute date
  postérieure.
- **Raison** : c'est le seul texte du SMIG fourni dans le corpus (`الأجر الأدنى المضمون لمختلف المهن في القطاعات غير
  الفلاحية.pdf`, p.2). Track B ne vérifie pas les revalorisations postérieures.
- **Décision** : D2 et D6.

## 9. Dernière grille servie sans confirmation

- **Effet** : au-delà de la date d'effet de la dernière table d'un secteur (par exemple 2024-01-01 pour la
  construction métallique), cette table est servie comme dernière grille du corpus, sans confirmation qu'elle est
  encore applicable à la date demandée. Les primes datées suivent la même règle. La réponse ne le signale pas encore :
  elle donne seulement la date d'effet de la table et le renvoi `D6`.
- **Raison** : le corpus ne contient pas de grille plus récente ; afficher l'avertissement seulement au-delà de la
  dernière date demande une évolution du moteur (section 6, n° 12).
- **Décision** : D6.

## 10. Construction métallique : prime de panier contradictoire

- **Effet** : 0,560 dinar par jour est servi dans le cas général et 0,160 quand l'employeur assure le transport
  quotidien, chacun tel qu'imprimé, avec une hypothèse FR/AR qui cite les deux textes.
- **Raison** : l'art. 51 (جديد) أ (p.16) fixe 560 millimes par jour ; l'art. 51 (جديد) ب, 2e alinéa, dit que le
  travailleur dont le transport est assuré ne perçoit que la prime de panier « évaluée à 160 millimes et prévue au
  paragraphe précédent », alors que ce paragraphe fixe 560. Le PDF se contredit ; aucun montant n'est choisi.
- **Décision** : D4 (mise à jour du 2026-11-28). Refuser seulement le cas « transport assuré » demande une évolution
  du moteur (section 6, n° 11).

## 11. Montants calculés et montants imprimés dans la réponse de calcul

- **Effet** : un montant obtenu par écart cumulé au-delà du dernier degré est servi dans le même champ
  `result.montant` qu'une case imprimée. Il se reconnaît seulement à `detail.regle_art13`, `n_paliers` et `ecart`.
  Il n'existe pas de champ commun qui dise si un montant est servi tel qu'imprimé ou calculé.
- **Raison** : le contrat de réponse n'a pas de tel champ ; l'ajouter demande une évolution du moteur. Aucune
  évolution du moteur n'est prévue avant la validation.
- **Équivalent en dinars** : `detail.montant_equivalent_tnd` (primes en millimes servies en v1) n'est pas arrondi.
  C'est un décalage de 3 rangs du montant imprimé, par exemple 416,666 millimes, soit 0,416666 dinar.
- **Décision** : D10 (écart cumulé) et D76 (équivalent en dinars).
