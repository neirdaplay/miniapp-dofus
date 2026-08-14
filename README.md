# Dofus Auto-Focus

Mini-application Windows qui **bascule automatiquement sur la fenêtre du personnage dont c'est le tour**, en combat, quand tu joues en multi-comptes.

Elle surveille en continu une petite zone de chaque client (typiquement le bouton **« Passer le tour »**, qui s'allume seulement pendant ton tour) et met la bonne fenêtre au premier plan dès qu'elle change d'état.

Aucune injection dans le client, aucune lecture mémoire, aucune action de jeu automatisée : l'app lit des pixels à l'écran et demande à Windows de changer de fenêtre active. Rien d'autre.

---

## Installation

**Prérequis :** Windows 10 ou 11, et [Python 3](https://www.python.org/downloads/) (coche bien **« Add Python to PATH »** pendant l'installation).

1. Récupère le dossier du projet.
2. Double-clique sur **`lancer.bat`**.

Le premier lancement crée un environnement Python isolé et installe la seule dépendance (numpy). Les suivants démarrent directement.

---

## Étape 1 — Vérifier que tes fenêtres sont lisibles

**C'est le point critique quand les clients sont empilés en plein écran.** Pour lire une fenêtre entièrement recouverte par une autre, Windows doit accepter de la redessiner à la demande — ce que certains clients refusent.

Lance tes 8 clients, puis double-clique sur **`diagnostic.bat`**. Tu obtiens une ligne par fenêtre :

```
[3] hwnd=396512 pid=7788
    titre  : Dofus Retro
    taille : fenetre 1920x1080, client 1920x1080
    CAPTURE : OK en 12 ms (ecart-type 47.30)
```

- **`CAPTURE : OK` partout** → la détection automatique va fonctionner, passe à l'étape 2.
- **`CAPTURE : NOIRE`** → cette fenêtre refuse d'être lue en arrière-plan. Essaie, dans l'ordre :
  1. passer le client en mode **fenêtré** ou **plein écran fenêtré** (jamais « plein écran exclusif ») ;
  2. désactiver l'accélération matérielle dans les options du client ;
  3. à défaut, utiliser les **raccourcis clavier** (voir plus bas) : ils ne dépendent d'aucune capture et fonctionnent toujours.

Si aucune fenêtre n'est trouvée, lance `lancer.bat --list` pour voir les titres réels et ajuste le filtre dans l'onglet *Réglages*.

---

## Étape 2 — Calibrer (une seule fois)

L'app ne sait pas à quoi ressemble « c'est mon tour » : tu le lui montres.

1. Lance un combat, puis ouvre l'app et clique sur **`Calibrer...`**.
2. **Choisis une fenêtre** dans la liste et clique sur **`Capturer l'aperçu`**.
3. **Trace un rectangle** à la souris sur la zone à surveiller.
   Le meilleur choix est le bouton **« Passer le tour »** : il s'allume uniquement pendant ton tour, et il est identique sur tous tes personnages.
   À éviter : le chronomètre qui défile, la barre de sorts, les PA/PM, le nom du perso, la timeline (elle change selon la composition du combat).
4. Quand c'est **au tour** du personnage sélectionné, clique sur **`C'est mon tour`**.
   Quand ce **n'est pas** son tour, clique sur **`Ce n'est pas mon tour`**.
   Deux ou trois échantillons de chaque suffisent. Tu peux changer de fenêtre source entre deux échantillons.
5. Surveille l'indicateur **`Test en direct`** :
   - *zone fiable* → c'est bon ;
   - *zone limite* / *zone trop peu contrastée* → les deux états se ressemblent trop, choisis une autre zone.
6. Clique sur **`Enregistrer`**.

La zone est mémorisée en coordonnées relatives : elle reste valable même si tes clients n'ont pas tous la même résolution.

---

## Utilisation

Une fois calibré, laisse l'app tournée et joue normalement. L'onglet *Personnages* montre en direct qui a la main :

| Colonne | Signification |
|---|---|
| **#** | Numéro de slot (= raccourci `Ctrl+Alt+<n>`) |
| **Personnage** | Nom que tu as donné (double-clic pour renommer) |
| **Détection** | `C'EST SON TOUR`, `ok`, `minimisee`, `capture noire`… |
| **Écart** | Distance aux deux références : `mon tour / pas mon tour`. Plus le premier chiffre est petit, plus la ressemblance est forte |
| **Suivi** | `non` = fenêtre ignorée par la détection |

### Raccourcis clavier globaux

| Raccourci | Effet |
|---|---|
| `Ctrl+Alt+P` | Activer / mettre en pause l'auto-focus |
| `Ctrl+Alt+1` … `Ctrl+Alt+8` | Aller directement sur le personnage n |
| `Ctrl+Alt+←` / `Ctrl+Alt+→` | Personnage précédent / suivant |

Ils fonctionnent depuis le jeu, et **même sans calibration** — c'est le mode de secours si la capture ne passe pas sur ta machine.

### Règle importante : l'app ne te vole jamais la main

Le basculement ne se déclenche **qu'au changement de tour**. Si tu reprends la main manuellement au milieu du tour de quelqu'un d'autre (Alt+Tab ou raccourci), l'app te laisse tranquille jusqu'au tour suivant.

---

## Réglages

| Réglage | Rôle |
|---|---|
| **Tolérance** | Écart maximal accepté avec la référence. Plus haut = détecte plus facilement, mais plus de faux positifs |
| **Cadence** | Délai entre deux vérifications. `0,35 s` est un bon compromis à 8 clients ; monte-le si l'app consomme trop |
| **Confirmations** | Nombre de mesures identiques exigées avant de basculer. Monte-le si l'app réagit à des animations |
| **Délai mini entre bascules** | Garde-fou contre les allers-retours |
| **Astuce ALT** | Simule un appui sur ALT quand Windows refuse le changement de fenêtre. À décocher si ça gêne en jeu |
| **Filtre sur le titre** | Expression régulière appliquée aux titres de fenêtres (`(?i)dofus` par défaut) |

Tout est enregistré dans `%APPDATA%\DofusAutoFocus\config.json`.

---

## Si ça ne marche pas

| Symptôme | Cause probable et solution |
|---|---|
| `capture noire` sur une ou plusieurs fenêtres | Le client refuse d'être redessiné en arrière-plan → mode fenêtré, accélération matérielle désactivée, ou raccourcis clavier |
| Aucune fenêtre détectée | Filtre de titre inadapté → `lancer.bat --list` puis ajuste le filtre dans *Réglages* |
| Ça bascule tout seul n'importe quand | Zone mal choisie (animée) ou tolérance trop haute → recalibrer sur le bouton « Passer le tour », monter *Confirmations* |
| Ça ne bascule jamais | Regarde la colonne *Écart* : si le premier chiffre reste élevé pendant ton tour, la zone n'est pas la bonne. Recalibre |
| La fenêtre ne passe pas devant | Windows bloque le changement de fenêtre → active l'*astuce ALT* dans *Réglages* |
| Zone décalée après un changement d'écran | Recalibre : la mise à l'échelle Windows a changé |
| Les raccourcis ne répondent pas | Déjà pris par une autre application → le journal indique lesquels ont échoué ; modifie-les dans le fichier de config |

---

## Comment ça marche

1. **Découverte** — toutes les 2 s, les fenêtres dont le titre correspond au filtre sont listées et triées par identifiant (ordre stable pendant toute la session).
2. **Capture** — pour chaque fenêtre, seule la zone calibrée est rapatriée en mémoire. Les fenêtres masquées passent par `PrintWindow(PW_RENDERFULLCONTENT)`, la fenêtre au premier plan par une capture d'écran directe (bien moins coûteuse).
3. **Empreinte** — la zone est réduite à une grille 12×12 de couleurs moyennes, soit 432 valeurs. C'est insensible à la résolution et au bruit de compression.
4. **Décision** — l'empreinte est comparée aux échantillons *mon tour* et *pas mon tour* ; le plus proche voisin gagne, à condition d'être nettement plus proche (marge configurable).
5. **Anti-rebond** — il faut N mesures consécutives identiques pour valider un changement d'état.
6. **Bascule** — uniquement quand le détenteur du tour change, et jamais deux fois de suite sur le même personnage.

---

## Limites connues

- **Windows uniquement** (l'app s'appuie sur l'API Win32).
- Une fenêtre **réduite dans la barre des tâches** ne peut pas être lue ; restaure-la.
- Un client en **plein écran exclusif** empêche à la fois la capture et le basculement propre : utilise le mode fenêtré.
- La calibration est **liée à ton interface** (thème, résolution, disposition). Si tu changes l'un des trois, recalibre.

---

## Développement

```bash
python -m pytest tests/ -q     # 101 tests, sans Windows
python -m dofus_focus --diag   # diagnostic de capture (Windows)
python -m dofus_focus --list   # toutes les fenêtres visibles (Windows)
```

| Module | Rôle |
|---|---|
| `config.py` | Configuration et calibration persistées en JSON |
| `detector.py` | Empreintes, classification, anti-rebond, politique de bascule — logique pure |
| `naming.py` | Identification stable des fenêtres |
| `winapi.py` | Couche Win32 en `ctypes` : énumération, capture, focus |
| `engine.py` | Boucle de surveillance et arbitrage |
| `hotkeys.py` | Raccourcis globaux (`RegisterHotKey` + boucle de messages) |
| `ui.py` | Interface Tkinter et assistant de calibration |

La couche Win32 est isolée dans `winapi.py` ; les tests la remplacent par un simulateur (`tests/conftest.py`), ce qui permet de valider tout le moteur — détection, arbitrage, cas dégradés — sans machine Windows.
