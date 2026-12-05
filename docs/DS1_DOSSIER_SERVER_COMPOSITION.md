# Composition serveur du parcours dossier

## Port disponible côté DS1

`DossierServerRuntime` dans `src/orchestrator/dossier_server.py` compose les services fournis par le serveur. L'hôte appelle `web_app.configure_dossier_server(runtime)` une fois au démarrage. Il n'existe aucun endpoint HTTP de configuration et aucun formulaire d'identifiants ajouté.

Les dépendances sont obligatoires et appelables :

| Dépendance | Contrat serveur |
| --- | --- |
| resolve_session(transport) | Retourne une AuthenticatedSession issue du middleware réel ; jamais reconstruite depuis un user_id ou un indicateur de confiance du formulaire. |
| verify_session(session) | Retourne exactement True si la session initiale est toujours reconnue et non révoquée. |
| load_cards(session=...) | Liste des cartes et références documentaires effectivement autorisées, rechargée après DS4 pour détecter les changements. |
| authorize(session=..., action=..., case_id=...) | Autorise cards, upload, create, attach, extract, confirm ou analyze ; case_id est None à la création, au catalogue et à l’import. Une autorisation est exigée avant traitement et avant restitution, et avant/après l'exécution DS4. |
| strict_backend(snapshot=..., session=...) | Fournisseur DS4 serveur avec run(live=True), ses propres plans DS2/DS5 et ses validations de confiance indépendantes. |
| contract_context_builder(...) | Builder documentaire DS4 décrit dans DS1_DS4_DOCUMENT_CONTEXT_ADAPTER.md ; aucun changement des réponses originales. |
| load_document_pair(organization_id=..., case_id=...) | Sélection indépendante des identifiants contrat et fiche. |
| ds3(request) | Service DS3 conforme au contrat officiel. |
| upload_document(session=..., body=..., mime_type=..., card_id=...) | Service de stockage : valide les octets et le format, enregistre la pièce et publie sa référence dans load_cards. Optionnel tant que l’import strict n’est pas utilisé ; absent, tout import configuré est refusé. |

`clock` utilise un timestamp Unix en secondes. La session de préparation, les confirmations et le snapshot conservent la même liaison. Une session expirée, différente ou révoquée est refusée. Une revue locale n'est jamais promue en revue authentifiée.

En mode configuré, les routes `/api/dossiers/*` utilisent ces services et ne retombent jamais sur l'acteur ou les cartes de démonstration si l'authentification échoue. Sans configuration, le parcours local existant reste disponible ; son analyse stricte reste bloquée.

## Ce qui est transmis et affiché

Le snapshot garde les document_id, evidence_id, subject_id, review_id, empreintes, réponses DS3 originales, champs et primes explicitement confirmés. `complete` doit être strictement True. La confiance minimale est 0,90. Le contexte documentaire et ses reçus restent séparés ; ils n'autorisent pas à eux seuls un calcul salarial.

La restitution web affiche les sections S7/S8 du fournisseur sous forme structurée, en conservant les citations, contradictions et valeurs manquantes. Les originaux présents dans les objets techniques hors sections ne sont pas automatiquement dupliqués dans l'écran. L'interface échappe le texte et refuse un résultat d'un autre dossier ou annonçant une conclusion juridique / validation humaine. Pendant l'analyse, les autres actions du dossier sont désactivées.

## Limites et raccordements collectifs

Ce port n'est ni un middleware d'authentification implémenté, ni une qualification E2E authentifiée réelle. Aucun mot de passe local n'est réintroduit. Le catalogue `/api/cards` et l’import `/api/documents/upload` utilisent également les services configurés, sans repli démo en cas de refus. Un import n’est restitué que si sa référence figure dans le catalogue serveur rechargé. Les autres routes historiques restent des parcours de démonstration ; ce port ne sécurise pas toute la plateforme en production.

Les dossiers et revues restent en mémoire, sans persistance après redémarrage. Le candidat P0, le fournisseur DS4 réel, les plans indépendants DS2/DS5 et la projection multi-documents S7/S8 restent à raccorder et qualifier sur une même révision. Les tests utilisent des services de confiance et réponses DS3/DS4 simulés explicitement ; ils ne revendiquent ni Gemini/OCR LIVE, ni validation juridique S9.

## Qualification locale

Branche actualisée avec main `2c35186` sans conflit. Suite orchestrator : 788 tests réussis en 85,02 s. Après le dernier contrôle de forme des références importées, 21 tests de composition serveur relancés : tous réussis (2,40 s). JavaScript : 8 contrôles de restitution S7/S8 et 5 scénarios de lecture groupée réussis. Les tests HTTP passent par les vraies routes, avec services serveur simulés explicitement. Aucun middleware externe, moteur DS4 final, Gemini ou OCR LIVE nouveau n’est revendiqué.
