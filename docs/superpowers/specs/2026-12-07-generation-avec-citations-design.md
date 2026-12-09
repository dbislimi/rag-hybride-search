# Génération avec citations vérifiables

## Intention
À partir d'une question, produire une réponse dont chaque affirmation est liée à
un extrait de la documentation Python 3.12 et à un lien vers sa section, pour que
le lecteur puisse vérifier. Dren écrit le code, Claude guide.

## Objectifs, hors périmètre, échecs
- Objectifs : réponse courte, citation par affirmation, lien avec ancre,
  contrôle automatique de chaque extrait.
- Hors périmètre : API, interface web, conversation à plusieurs tours, contrôle
  que l'extrait justifie réellement l'affirmation.
- Échec même si « ça marche » : afficher comme vérifié un extrait absent du
  passage, ou un lien inventé par le modèle.

## Contraintes
Tout en local : Ollama, `qwen3.5:4b-16k`, GPU de 6 Go.

## Approches
- **A (retenue)** : le modèle renvoie des affirmations avec numéro de passage et
  extrait copié, le code vérifie. Les échecs sont visibles, mais un petit modèle
  peut reformuler et voir ses extraits rejetés.
- **B** : texte libre avec marqueurs, le reranker choisit la phrase. Plus fluide
  et toujours authentique, mais la phrase peut ne rien prouver.

## Conception
1. **Ancres** (`ingestion/`) : `source` devient `page.html#id`, avec l'`id` de la
   `<section>` correspondant au titre le plus profond du chunk. Le texte et les
   `_id` des chunks ne changent pas, donc les index restent valables.
2. **Recherche** : `search_reranked()`, 5 passages.
3. **Génération** (`generation/`) : passages numérotés, sortie Pydantic :
   `answerable` et une liste de `{text, passage, quote}`.
4. **Vérification** : le numéro existe et `quote` est une sous-chaîne du passage,
   après normalisation des espaces, des apostrophes et des guillemets
   typographiques, et retrait des guillemets doubles qui entourent `quote`.
5. **Affichage** : `uv run python -m generation.answer "question"`. Le code
   construit les liens à partir du numéro de passage.

## Choix proposés par Claude
- Une affirmation dont l'extrait échoue reste affichée, marquée « non vérifiée »,
  sans citation.
- Si les passages ne répondent pas à la question, le système le dit.
- Questions et réponses en anglais : le modèle d'embedding est anglophone.

## Réussite
Sur une vingtaine de questions, mesurer la part d'extraits vérifiés, et relire à
la main si les extraits justifient les affirmations.

## Laissé à l'implémentation
Texte du prompt, noms des fonctions, mise en forme exacte de la sortie.
