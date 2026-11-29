# Design System & Direction Artistique — SCI Hellenvilliers (« Carnet de Domaine & Planche d'Architecte »)

> **Source canonique Obsidian** : `skills/Design et Identite Visuelle SCI Hellenvilliers.md` & `notes/Magasin de Taches Unifie SCI Hellenvilliers.md` (29/11/2026).
> Ce document remplace l'esthétique générique héritée de l'ancien portail (badges empilés, callouts pastel, modales boxed rigides, dégradés SaaS, émojis décoratifs partout) par une identité éditoriale normande originale, calme et non-IA.

## 1. Palette de Matières (Tokens CSS / Tailwind)

| Rôle | Nom | Hex | Usage |
| :--- | :--- | :--- | :--- |
| Fond page | Papier Calcaire | `#F6F2EA` | Arrière-plan général chaleureux (remplace `#f8fafc`) |
| Surface carte | Lin Naturel | `#FCFBF8` | Cartes actives, tiroirs latéraux, formulaires |
| Surface calme | Pierre Douce | `#EDE7DB` | Tâches déjà prises (second plan), zones neutres |
| Filet | Filet Calcaire | `#DDD5C7` | Bordures `1px` nettes (remplace `shadow-sm/md`) |
| Filet actif | Pierre Chaude | `#B9AD98` | Survol de carte, état focus calme |
| Encre 1 | Encre d'Ardoise | `#1C2320` | Titres et corps principal (contraste 13.8:1) |
| Encre 2 | Pierre Foncée | `#535B55` | Descriptions, sous-titres (contraste 6.4:1) |
| Encre 3 | Mousse Grisée | `#7A827B` | Horodatages, compteurs secondaires |
| Accent 1 | Vert Cyprès Normand | `#1E4D3E` (soft `#E6EFEA`) | Identité domaine, CTA primaire, badge `Sur place` |
| Accent 2 | Terre Cuite / Brique | `#B44D32` (soft `#F8EAE5`) | Urgence immédiate, alerte matérielle réelle |
| Accent 3 | Laiton Ancien | `#9A7026` (soft `#F6EFE0`) | Points, valeur dynamique, prime de boudage |
| Accent 4 | Bleu Ardoise | `#35586C` (soft `#E8EFF3`) | Badge `À distance`, repères neutres |

## 2. Typographie & Géométrie

- **Titres & Cartes** : `Fraunces` (ou `Newsreader`), `font-weight: 500–600`, `line-height: 1.15`, `letter-spacing: -0.015em`.
- **Corps & UI** : `DM Sans` (ou `Atkinson Hyperlegible Next`), `15px–16px`, `line-height: 1.6`.
- **Chiffres tabulaires** : `JetBrains Mono` (`tabular-nums`) pour points, montants €, températures, références.
- **Rayons stricts** : `6px` boutons/champs/étiquettes, `10px` max cartes/tiroirs (**bannir** `rounded-2xl`, `rounded-3xl`, `rounded-full` systématique).
- **Ombres** : `none` sur les cartes (filet `1px solid #DDD5C7`), ombre très légère uniquement sur les tiroirs latéraux ouverts.

## 3. Règles Anti-IA Obligatoires

1. **Max 2–3 repères visuels par carte** (supprimer la soupe de 9 badges empilés dans `TaskCard.jsx`).
2. **Zéro callout pastel générique et zéro structure « Markdown rendu »** : textes sobres séparés par filets `1px`.
3. **Tiroirs Latéraux (« Fiches de domaine »)** : remplacer les modales centrées rigides (header gris + titre + `X`) par un slide-over `720–860px` pleine hauteur sur fond `#FCFBF8` avec contenu à gauche et fil familial vivant à droite.
4. **Dosage nuancé des émojis** : **0 émoji** dans la navigation, les titres, les boutons, les badges, les filtres et les sujets d'e-mails ; icônes filaires `1.5px` sobres. Émojis réservés aux échanges humains (chat familial, réactions, touches légères de Mr. Collins).
5. **Zéro dégradé flashy ni animation gratuite** : retirer `.progress-shimmer`, `.animate-pulse-urgent` et `bg-gradient-to-r`.

## 4. Spécification du « Magasin de Tâches » Unifié (`/taches`)

- **Grille unifiée Présentiel + Distance** : badge très clair `Sur place` (Vert Cyprès) vs `À distance` (Bleu Ardoise) + filtre rapide `Tout / Sur place / À distance / Collectives` + labels métier.
- **Hiérarchie** : (1) Tâches disponibles en haut, triées par **valeur dynamique décroissante** ; (2) Rail dédié **Missions de chacun** (tâches collectives « tout le monde doit le faire ») ; (3) Tâches déjà prises en second plan (`#EDE7DB`) avec nom du titulaire.
- **Aperçu carte** : Titre + 2 lignes de contexte + dernier extrait/compteur de discussion + titulaire ou CTA `Prendre` + valeur dynamique en laiton (`7 pts ↗ +2`).
- **Valorisation dynamique des tâches boudées** :
  `V(t) = round(min(V_max, V_0 + k_u * n_pass + Bonus_Temps(deadline, u)))` avec `V_max = min(round(2.2 * V_0 + 3), 18)`, figée au moment de la prise (`locked_points`).
- **Tâches collectives (`task_mode = 'collective'`)** : frise des `N` associés concernés (`Henri ✓`, `Eugénie ○`...), compteur `3/7 fait`, bouton individuel `J'ai fait ma part`, clôture auto à `N/N`, rétribution fixe (sans prime de boudage).
