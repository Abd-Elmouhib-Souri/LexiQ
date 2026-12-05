# Contrat DS3 — Document Intelligence (ds3.v2)

La v2 aligne la réponse DS3 sur le schéma commun (`common.v0`, et `common.v1` en préparation) et ajoute les
champs de fiche de paie dont DS1 a besoin pour alimenter DS5. Le mock `ds3.v1` reste disponible pendant la
transition (`docs/CONTRACT_DOCUMENT_INTELLIGENCE.md`).

## Interface

```python
from src.document_intelligence.contract.v2.mock import handle_request, list_operations

response = handle_request(request)   # dict JSON en entrée, dict JSON en sortie, jamais d'exception
```

Quand le service réel sera prêt, seul l'import changera ; `computed_by` passera de
`document_intelligence.mock` à `document_intelligence.service`, et `mode` de `mock` à `live`.

## Fichiers

| Fichier | Contenu |
|---|---|
| `src/document_intelligence/contract/v2/models.py` | modèles Pydantic du contrat |
| `src/document_intelligence/contract/v2/mock.py` | mock : `handle_request`, `list_operations` |
| `src/document_intelligence/contract/v2/generate_examples.py` | régénère schémas et exemples |
| `data/mock_cards/schemas/document_intelligence_request.v2.schema.json` | schéma JSON de la requête |
| `data/mock_cards/schemas/document_intelligence_response.v2.schema.json` | schéma JSON de la réponse |
| `data/mock_cards/schemas/document_intelligence_operations.v2.json` | opérations et champs obligatoires |
| `data/mock_cards/document_intelligence_requests_demo.v2.json` | 11 requêtes d'exemple et leurs réponses |
| `src/document_intelligence/tests/test_document_intelligence_mock_v2.py` | tests (dont conformité au schéma commun) |

Régénérer après une modification : `python -m src.document_intelligence.contract.v2.generate_examples`.

## Requête

```json
{
  "contract_version": "ds3.v2",
  "request_id": "req-101",
  "lang": "fr",
  "case_id": "case_015",
  "operation": "analyze_document",
  "context": {"organization_id": "org_demo", "user_id": "user_comptable_01", "role": "accountant",
              "card_id": "company_042", "card_type": "company"},
  "document": {"document_id": "doc_7f3a", "card_id": "company_042", "file_name": "paie_mars_2026.pdf",
               "mime_type": "application/pdf", "storage_ref": "tradrly://cards/company_042/documents/doc_7f3a"},
  "options": {"expected_type": "fiche_de_paie", "min_confidence": 0.9}
}
```

Nouveau par rapport à la v1 : `lang` (`fr` / `ar`, **obligatoire**) et `case_id` (facultatif, repris dans la
réponse). Opérations : `analyze_document` (résultat `DocumentAnalysis`) et `extract_wage_grid` (résultat `WageGrid`).

**Seuil de confiance.** `options.min_confidence` est seulement indicatif : DS3 **n'applique aucun seuil**. Il
renvoie toujours la confiance réelle de chaque champ (`fields[...].confidence`), et c'est le **consommateur** qui
décide quoi en faire. DS1 exige **0,90** avant tout calcul DS5 ; en dessous, le champ reste **visible** (avec sa
citation) mais **ne peut pas être sélectionné** pour un calcul. Le champ n'a donc pas de valeur par défaut (voir
D39).

## Réponse : que faire selon le statut

| `status` | Contenu | Ce que fait DS1 |
|---|---|---|
| `ok` et `result.complete = true` | `result`, au moins une citation | afficher les champs pour confirmation |
| `ok` et `result.complete = false` | une ou plusieurs valeurs à `null` avec `unreadable_reason` | afficher ce qui est lu ; demander à l'utilisateur les valeurs manquantes ; pas de calcul automatique sur un champ `null` |
| `refus` | `refus { code, message_fr, message_ar }`, `result = null`, aucune citation | afficher le message dans la langue de l'utilisateur |
| `erreur` | `erreur { type, message_fr, message_ar }`, `retryable` | si `retryable = true`, proposer de réessayer |

Champs présents dans toutes les réponses : `contract_version`, `request_id` (ou `null` si illisible), `status`,
`refus`, `computed_by`, `mode`, `operation`, `card_id`, `document_id`, `citations`, `result`, `warnings`,
`ds3_code`, `meta`. Les clés `erreur` et `retryable` n'apparaissent que si `status = "erreur"`, et `case_id`
seulement s'il a été envoyé (règles de `common.v0`).

**Correspondance des codes** (`ds3_code` garde le code détaillé pour le diagnostic) :

| `ds3_code` | `status` | `refus.code` / `erreur.type` |
|---|---|---|
| `INVALID_REQUEST`, `UNSUPPORTED_OPERATION`, `FILE_EMPTY_OR_CORRUPTED`, `FILE_TOO_LARGE` | `refus` | `PARAM_INVALIDE` |
| `UNSUPPORTED_FORMAT` | `refus` | `HORS_SCOPE` |
| `ACCESS_DENIED` | `refus` | `ACCES_REFUSE` (message neutre ; `document_id` non renvoyé) |
| `UNREADABLE_DOCUMENT`, `NO_TABLE_FOUND` | `refus` | `SOURCE_MANQUANTE` |
| `TIMEOUT`, `INTERNAL_ERROR` | `erreur` | même valeur que `ds3_code` |

## Citations de document

```json
{"citation_id": "c7", "document_id": "doc_7f3a", "page": 1, "bbox": [400, 300, 470, 318],
 "excerpt": "Salaire de base 424.100"}
```

`bbox` = `[x0, y0, x1, y1]` en points PDF, origine en haut à gauche, ou `null` si la position n'est pas connue
(toujours `null` pour un DOCX, dont la mise en page n'est pas fixe : `page` est alors la page logique, D45 ; et pour
un XLSX ou un CSV : `page` est la feuille et le numéro de ligne de `citation_id` est la rangée, D113).
Chaque `citation_id` d'un champ, d'une ligne de paie ou d'une grille renvoie à une citation de la liste.

**Portée de la vérification.** DS3 vérifie que la valeur figure bien dans la **ligne citée**, pas en face du bon
libellé. Sur une ligne qui porte plusieurs nombres (« Salaire de base  208  2.388  496.704 »), une valeur juste
mais rattachée au mauvais libellé n'est pas détectée. La confiance et la citation restent donc à vérifier par
l'utilisateur (écran de revue DS1). Renforcer ce contrôle (associer chaque valeur à sa colonne) est une amélioration
prévue, notée dans D32.

## Champs de la fiche de paie

Chaque champ : `{value, value_type, confidence, citation_id, unreadable_reason, currency}`. Les 15 champs sont
toujours présents ; un champ non imprimé vaut `null` avec `unreadable_reason = "absent_du_document"` (cela ne rend
pas le résultat incomplet).

| Champ | `value_type` | Exemple | Pour DS5 |
|---|---|---|---|
| `employee_name` | `texte` | `Ahmed Ben Salah` | — |
| `period_start`, `period_end` | `date` | `2026-03-01`, `2026-03-31` | `date` = `period_start` |
| `hire_date` | `date` | `2019-09-01` | `anciennete_annees` calculée par DS1 |
| `seniority_years_printed` | `texte` | `6 ans 6 mois` | contrôle seulement |
| `category` | `texte` | `3`, `1B` (`1 ب` normalisé) | `categorie` |
| `sub_category` | `texte` | `II` | `sous_categorie` |
| `grade` | `entier` | `2` | contrôle de cohérence |
| `job_qualification` | `texte` | `Agent administratif` | `population`, `groupe` : proposés par DS1, confirmés par l'utilisateur |
| `employment_status` | `enum` : `permanent`, `temporaire`, `occasionnel` | `permanent` | idem |
| `pay_mode` | `enum` : `mensuel`, `horaire` | `mensuel` | `mode` |
| `work_hours_regime` | `entier` | `48` | `regime_heures` |
| `base_salary`, `gross_salary`, `cnss_employee` | `montant` | `424.100` | détection d'anomalie (tolérance 0,010 TND) |

`pay_lines` (à côté de `fields`) : primes et indemnités imprimées, `{label, amount, confidence, citation_id,
unreadable_reason}` ; le `code` de prime DS5 est une interprétation confirmée par l'utilisateur.

Conversion fixe de `work_hours_regime` : 208 h/mois → `48` ; 173,33 h/mois → `40` ; valeur hebdomadaire 40, 42 ou 48
reprise telle quelle (42 : D43, sans équivalent mensuel) ; toute autre valeur → `null` avec `valeur_incoherente`. L'unité imprimée est respectée
(« 48 h/semaine » → `48`, « 208 h/mois » → `48`, aussi en arabe : « في الأسبوع », « في الشهر ») ; une valeur qui ne va
pas avec son unité (« 208 h/semaine », « 48 h/mois ») → `null` avec `valeur_incoherente`.

Formats : montant = chaîne à 3 décimales (`"424.100"`, à lire en `Decimal`) ; date = `AAAA-MM-JJ` ; entier = chiffres.
Le modèle Pydantic refuse toute valeur qui ne respecte pas son `value_type`.

## Champs du contrat de travail (D44)

`document_type = "contrat_travail"`. Même forme de champ que la fiche de paie ; les 15 champs sont toujours présents.

| Champ | `value_type` | Exemple | Pour DS4 |
|---|---|---|---|
| `employee_name`, `employer_name` | `texte` | `Ahmed Ben Salah` | parties |
| `contract_type` | `enum` : `CDI`, `CDD` | `CDI` | seulement si le type est imprimé, **jamais déduit d'une date de fin** |
| `start_date`, `end_date`, `signature_date` | `date` | `2019-09-01` | dates |
| `trial_period` | `texte` | `6 mois` | — |
| `job_qualification` | `texte` | `Agent administratif` | comparaison avec la fiche |
| `category` | `texte` | `3` | comparaison avec la fiche |
| `grade` | `entier` | `2` | comparaison avec la fiche |
| `base_salary` | `montant` | `641.013` | contradiction avec la fiche ; « selon la grille » → `null` |
| `salary_unit` | `enum` : `mensuel`, `horaire`, `journalier` | `mensuel` | — |
| `work_hours_regime` | `entier` | `42` | divergence avec la fiche (mêmes règles, D43) |
| `collective_agreement`, `sector` | `texte` | `Convention collective de la construction métallique` | — |

`pay_lines` : primes et indemnités imprimées dans le contrat. Un type ambigu (« CDI ou CDD »), « Durée à
déterminer » ou un autre mot → `null` avec `valeur_incoherente`, le mot reste dans la citation.

**Devise** (D44). DS3 cherche le **dinar tunisien** sur la ligne citée (TND, DT, D.T., د.ت, dinars, دينار).
- Autre devise ou devise ambiguë sur la ligne (autre dinar, code ISO collé au montant comme `CAD`, `JPY`, `SAR`,
  euros, €, $, ou deux devises) → `null` (`valeur_incoherente`), citation gardée, aucune conversion (tous les
  documents).
- Contrat de travail, aucune devise sur la ligne (salaire ou prime) → `null` (`valeur_incoherente`),
  `complete = false`, citation gardée (le montant imprimé reste visible), avertissement « devise non établie ».
- Fiche de paie, aucune devise sur la ligne → montant rendu en TND (les fiches tunisiennes n'en impriment pas).

**Choix du profil.** `expected_type = "contrat_travail"` : un seul appel Gemini, avec les consignes du contrat. Sans
`expected_type` : lecture en fiche de paie, puis deuxième lecture si Gemini répond « contrat de travail ».
`expected_type = "fiche_de_paie"` : pas de deuxième lecture.

## Champs de la facture (D112)

`document_type = "facture"`. Même forme de champ ; les 13 champs sont toujours présents.

| Champ | `value_type` | Exemple |
|---|---|---|
| `invoice_number` | `texte` | `F-2026-0142` |
| `invoice_date`, `due_date` | `date` | `2026-03-15` |
| `supplier_name`, `client_name` | `texte` | `Atlas Services SARL (fictive)` |
| `supplier_tax_id`, `client_tax_id` | `texte` | `1234567/A/M/000` |
| `currency` | `enum` : `TND` | `TND` |
| `total_ht`, `total_vat`, `stamp_duty`, `total_ttc` | `montant` | `1488.500` |
| `vat_rate` | `entier` | `19` |

`pay_lines` : les articles (désignation, montant hors taxes de la ligne). Rien n'est calculé : un total non imprimé
reste `null`, un `total_ht` cité sur la ligne d'un article aussi. Devise autre que le dinar (lue, ou imprimée ailleurs
dans la facture) ou devise illisible → aucun montant renvoyé (`valeur_incoherente`, citations gardées). Dinar
tunisien imprimé nulle part dans la facture → aucun montant renvoyé non plus (devise non établie, citations gardées,
`complete = false`). Un montant refusé pour sa devise a `currency = null` et n'apparaît pas dans le résumé. Total TTC imprimé différent de HT + TVA + timbre (au-delà de 0,010) → avertissement, valeurs
inchangées.

## Grille de salaires (`extract_wage_grid`)

Inchangée depuis la v1, sauf `sector_code` : le code DS2 du secteur, pris dans la table commune
`src/shared/sectors/sectors.v0.json` (D30), seulement si le libellé arabe ou le titre exact de la convention
correspond (jamais à partir d'un alias, trompeur sur un document : « sécurité sociale », « virement bancaire ») ;
sinon `null`. Le mock renvoie `gardiennage_securite_transport_fonds`.
`sector_ar` reste fourni. La citation est une citation de document (page 21, `bbox = null`).

**En live (D114).** Gemini indique seulement les lignes (titre, secteur, date d'effet, base légale, unité, ligne des
échelons, ligne des anciennetés, une ligne par catégorie) ; **le code lit les montants** : les échelons dans l'ordre
écrit de leur ligne, puis les montants de chaque catégorie dans le même ordre (le k-ième montant au k-ième
échelon). Si une catégorie n'a pas autant de montants que d'échelons, aucun de ses montants n'est rendu
(`valeur_incoherente`). Chaque `WageValue` cite la ligne de sa catégorie (`citation_id`, nouveau, facultatif).
`title`, `sector_ar`, `effective_date`, `legal_basis`, `unit` valent `null` s'ils ne sont pas imprimés ; `unit` peut
aussi être `TND/heure` ou `TND/jour` ; `GradeInfo.duration_years` et `seniority` valent `null` si l'ancienneté n'est
pas un intervalle imprimé. Catégorie oubliée (numéros qui ne font pas 1, 2, …, n, ou ligne non citée qui a la
forme d'une ligne de catégorie, même avec une case vide) → `complete = false` et avertissement. `unit` n'est
`TND/…` que si la ligne de l'unité imprime le dinar ; devise étrangère → `unit = null` et aucun montant ; devise
absente → `unit = null`, montants gardés. Ligne de catégorie en autre devise → aucun montant de cette catégorie.
Pour une grille, `complete = true` veut dire exploitable automatiquement : toutes les cases, aucune catégorie
manquante, unité en dinars et date d'effet lues. Sans grille : `refus` `SOURCE_MANQUANTE` (`NO_TABLE_FOUND`). Un
consommateur ne suppose jamais `TND/mois` ni une date d'effet.

## Comportement du mock

| Requête | Réponse |
|---|---|
| fiche de paie normale | `ok`, complète, en français |
| nom de fichier contenant `illisible` | `ok`, `complete = false`, `cnss_employee = null` (`zone_illisible`) |
| nom de fichier contenant `arabe` | `ok`, fiche en arabe, catégorie `1 ب` → `1B`, 173,33 h → `40` |
| `extract_wage_grid` | grille n° 2 du gardiennage (catégories 1 et 15) |
| document d'une autre carte | `refus` `ACCES_REFUSE` |
| extension non supportée (`.zip`…) | `refus` `HORS_SCOPE` |
| nom contenant `corrompu` | `refus` `PARAM_INVALIDE` |
| nom contenant `blanc` | `refus` `SOURCE_MANQUANTE` |
| requête non conforme (ex. `lang` manquant) ou opération inconnue | `refus` `PARAM_INVALIDE` |
| nom contenant `timeout` | `erreur` `TIMEOUT`, `retryable = true` |

Le résumé (`summary`) suit la langue demandée (`lang`). Toutes les données de fiche de paie sont fictives.

## Service réel (mode live)

```python
from src.document_intelligence.service import handle_request   # au lieu de ...contract.v2.mock
response = handle_request(request)                              # même contrat ds3.v2, mode = "live"
```

Même entrée et même sortie que le mock : seules les valeurs changent (`mode = "live"`,
`computed_by = "document_intelligence.service"`). Le service ne lève jamais d'exception.

**Disponible en live aujourd'hui :** `analyze_document` sur une **fiche de paie, un contrat de travail ou une
facture en PDF, PNG, JPG, DOCX, XLSX ou CSV** (D41, D44, D45, D112, D113), et `extract_wage_grid` sur les mêmes
formats (D114). Un XLSX ou un CSV est lu sans OCR, une
ligne par rangée (`p1_l15` = feuille 1, rangée 15), avec ce que le tableur affiche et des citations sans bbox (D113). Un DOCX est lu comme texte natif, sans OCR, avec des citations sans bbox (D45). Le
texte natif du PDF est lu d'abord ; les zones image, les pages scannées et les images sont lues par l'OCR de la
partie A (PaddleOCR PP-OCRv5, arabe et français), seulement s'il reste quelque chose à lire et si l'OCR est
disponible sur le serveur (PaddleOCR installé et `DS3_CACHE_DIR` défini : backend en arrière-plan, D42 ; pour les
démonstrations seulement, `DS3_OCR_INPROCESS=1`). Une ligne lue par
l'OCR porte sa confiance réelle, sans seuil : sous 0,90, DS1 l'affiche mais ne permet pas de l'utiliser pour un
calcul. Pour une image, les `bbox`
sont en points d'une page virtuelle de `pixels × 72 / dpi` points (300 DPI par défaut).

**Lecture OCR en arrière-plan (D42).** À la première question sur un document qui demande l'OCR, la réponse est
`erreur` `TIMEOUT` avec `retryable = true` (« Lecture du document en cours : réessayez dans quelques instants. ») :
l'OCR tourne en arrière-plan, dans un processus séparé (environ 30 s par page sur CPU). DS1 repose la question plus
tard (bouton Réessayer). **Tant que la lecture n'est pas terminée, chaque nouvel essai reçoit la même réponse
`TIMEOUT` réessayable** (l'OCR n'est pas relancé). Le résultat gardé en cache n'est servi **qu'une fois la lecture
achevée** : jamais de résultat partiel. Un PDF entièrement natif ne passe jamais par l'OCR.

**Limite de l'OCR.** Un chiffre **perdu** par l'OCR est attrapé par la vérification (le champ reste à `null`). Un
chiffre **remplacé** (424,700 lu au lieu de 424,100) ne l'est pas, puisqu'il figure dans la ligne lue. Ce qui
protège contre ce cas : sous 0,90, DS1 affiche le champ sans permettre de l'utiliser pour un calcul ; à 0,90 ou
plus, l'utilisateur doit le confirmer explicitement, en voyant la citation.

Le reste donne un refus clair, en français et en arabe :

| Demande | Réponse live |
|---|---|
| `extract_wage_grid` sur un document sans grille | `refus` `SOURCE_MANQUANTE` (`NO_TABLE_FOUND`) (D114) |
| fichier autre que PDF, PNG, JPG, DOCX, XLSX, CSV (ex. `.xls`, `.xlsm`, `.ods`) | `refus` `HORS_SCOPE` (`UNSUPPORTED_FORMAT`) |
| XLSX ou CSV cassé ou piégé | `refus` `PARAM_INVALIDE` (`FILE_EMPTY_OR_CORRUPTED`) (D113) |
| DOCX cassé ou piégé (pas une archive, XML invalide, partie trop grosse, entité externe) | `refus` `PARAM_INVALIDE` (`FILE_EMPTY_OR_CORRUPTED`) (D45) |
| image alors que l'OCR n'est pas disponible sur le serveur | `refus` `HORS_SCOPE` (`UNSUPPORTED_FORMAT`), message « OCR non installé ou pas activé », décidé avant toute lecture |
| `expected_type` autre que `fiche_de_paie`, `contrat_travail` ou `facture` | `refus` `HORS_SCOPE` (`UNSUPPORTED_FORMAT`) |
| lecture OCR en cours (première question, et chaque nouvel essai tant qu'elle n'est pas terminée) | `erreur` `TIMEOUT`, `retryable = true` (D42) |
| document où ni la couche texte ni l'OCR ne lisent rien | `refus` `SOURCE_MANQUANTE` (Gemini n'est pas appelé) |
| lecture OCR en échec : PDF | lecture native seule, avertissement « OCR interrompu » (`SOURCE_MANQUANTE` si rien n'est lisible) |
| lecture OCR en échec : image valide | `refus` `SOURCE_MANQUANTE` (`UNREADABLE_DOCUMENT`), jamais `FILE_EMPTY_OR_CORRUPTED` |
| cache OCR du serveur inutilisable (incident serveur) | PDF : lecture native seule, avertissement ; image : `erreur` `INTERNAL_ERROR` |
| image corrompue | `refus` `PARAM_INVALIDE` (`FILE_EMPTY_OR_CORRUPTED`) |
| Gemini indisponible | `erreur` `INTERNAL_ERROR`, `retryable = true` |

**Stockage (provisoire, D40).** Le fichier est lu dans un dossier racine, donné par la variable d'environnement
`DS3_STORAGE_ROOT` (ou `storage_root_dir=`). Formes de `storage_ref` acceptées :
- `tradrly://cards/<card_id>/documents/<document_id>` → `<racine>/cards/<card_id>/documents/<document_id>/<file_name>`
  (ou `<racine>/cards/<card_id>/documents/<file_name>`) ;
- `local://<chemin relatif>` → `<racine>/<chemin relatif>`, pour les tests et les démonstrations.

Refusé sans lire le fichier (`ACCES_REFUSE`) : un document d'une autre carte, un `storage_ref` d'une autre carte,
un chemin qui sort du dossier racine. Un `file_name` contenant un dossier est refusé (`PARAM_INVALIDE`).
Fichier introuvable ou vide : `PARAM_INVALIDE` ; plus de 20 Mo : `FILE_TOO_LARGE`. Stockage non configuré :
`erreur` `INTERNAL_ERROR`. L'accès au stockage réel de Tradrly reste à définir avec DS1 et le backend.

**Démonstration** (clé Gemini dans `.env`, document fictif) :

```bash
python -m src.document_intelligence.service src/document_intelligence/evaluation/demo_live/requete_fiche_01.json --root src/document_intelligence/evaluation/golden_sets/documents
```

## Conformité au schéma commun

Les tests valident chaque réponse d'exemple contre `common.v0` complété des deux ajouts acceptés pour
`common.v1` : la citation de document (`document_citation`) et le code de refus `ACCES_REFUSE`. Les refus et
erreurs sans ces ajouts sont déjà valides contre `common.v0` tel quel. Quand `common.v1` sera dans le dépôt, le
test pointera directement sur ce fichier.
