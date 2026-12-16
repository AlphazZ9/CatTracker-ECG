# Dépannage

*[English version](TROUBLESHOOTING.md)*

Commencez par le journal et l'autotest : à eux deux, ils disent ce qui n'a
pas marché dans la plupart des cas, et ce sont eux qu'il faut joindre à un
signalement de bug.

## Où est le journal ?

**More → Open log folder** dans l'application l'ouvre. Sinon, c'est le
dossier `logs` du dossier des sessions, dans votre dossier personnel :

| Système | Dossier                             |
|---------|-------------------------------------|
| macOS   | `~/.ecg_sessions/logs`              |
| Windows | `%USERPROFILE%\.ecg_sessions\logs`  |
| Linux   | `~/.ecg_sessions/logs`              |

Envoyez `ecg_qt.log` (et `ecg_qt.log.1`… si le problème est plus ancien).
Chaque erreur inattendue y est écrite avec sa trace complète, même quand
aucune fenêtre ne s'est affichée. Quatre fichiers d'1 Mo au plus sont
gardés. Le journal contient des chemins de fichiers et des messages, aucune
donnée de signal.

Le lanceur en un clic a son propre journal pour les erreurs d'avant le
démarrage : `dernier_lancement.log` dans `%LOCALAPPDATA%\TomECG` (Windows) ou
`~/Library/Application Support/TomECG` (macOS).

## L'application ne démarre pas : lancez l'autotest

L'autotest ouvre la fenêtre et ses onglets puis, si on lui donne un
enregistrement, y lance Detect peaks, Analyze et Measure intervals (ce
dernier passe par les processus de calcul parallèle), et écrit `ok …` ou
l'erreur dans le fichier nommé après l'option. Il ne modifie rien.

- Application autonome, Windows (PowerShell, dans le dossier extrait) :
  `& ".\Tom ECG Analysis.exe" --self-test "$env:USERPROFILE\Desktop\self_test.txt"`
- Application autonome, macOS (Terminal) :
  `"/Applications/Tom ECG Analysis.app/Contents/MacOS/Tom ECG Analysis" --self-test ~/Desktop/self_test.txt`
- Depuis le code ou l'environnement du lanceur :
  `python -m ecg --self-test self_test.txt tests/fixtures/synthetic_mouse_ecg.mat`

Si le test passe mais que l'application ne s'ouvre pas d'un double-clic,
c'est l'ordinateur (antivirus, droits) qui la bloque, pas l'application.

**Windows, « Failed to load Python DLL … python312.dll ».** Le dossier
extrait est incomplet (extrayez tout le zip, pas seulement le `.exe`), un
antivirus a supprimé un fichier, ou le dossier est dans un dossier OneDrive
synchronisé. Détails dans [packaging/README_BUILD.md](../packaging/README_BUILD.md).

## macOS : « ne peut pas être ouvert » (Gatekeeper)

Ni l'application ni le lanceur ne sont signés par un développeur Apple :
macOS bloque la première ouverture.

- macOS 15 (Sequoia) ou plus récent : essayez de l'ouvrir une fois, cliquez
  sur **Terminé**, puis *Réglages Système > Confidentialité et sécurité* >
  **Ouvrir quand même**, et confirmez avec votre mot de passe.
- macOS 14 ou plus ancien : clic droit (ou Ctrl-clic) > **Ouvrir** > **Ouvrir**.
- « est endommagé et ne peut pas être ouvert » (fréquent sur Apple Silicon
  pour une application téléchargée) : dans le Terminal,
  `xattr -cr "/Applications/Tom ECG Analysis.app"`. Pour le lanceur :
  `xattr -d com.apple.quarantine "/chemin/vers/Lancer ECG.command"` (glissez
  le fichier dans le Terminal pour taper son chemin), et `chmod +x` sur le
  même chemin si macOS dit que le fichier n'est pas exécutable.

## Qt : la fenêtre ne s'ouvre pas

L'interface utilise Qt (PySide6), fourni avec l'application et installé par
les lanceurs.

- **Linux, « libEGL.so.1: cannot open shared object file »** (ou une autre
  `lib…so` manquante) : Qt a besoin de quelques bibliothèques du système, par
  exemple sous Ubuntu
  `sudo apt install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`.
- **Avec votre propre Python** : installez les versions avec lesquelles
  l'application est testée,
  `pip install -r requirements.txt -c packaging/constraints.txt`
  (voir [Dépendances](DEPENDENCIES.md), en anglais).

## Le fichier s'ouvre sur le mauvais canal

Aucun nom de canal n'est supposé : ouvrir un fichier liste ses canaux et
demande lequel analyser (un fichier qui n'a qu'un canal analysable le prend
directement). **Choose channel…** sur la fiche Recording (cliquez sur le nom
du fichier dans l'en-tête) charge un autre canal du fichier ouvert. Si
**Open the most ECG-like channel directly** est coché dans Settings,
l'application ouvre sans demander le canal qui ressemble à un ECG :
décochez-le pour que la question revienne.

## Trous dans le signal (échantillons manquants)

Un fichier peut contenir des échantillons manquants (valeurs NaN ou
infinies : pause de l'enregistreur, paquet perdu, export avec des trous).
Ils sont repérés au chargement ; chaque trou devient une zone bruitée à part,
note *Missing samples*, élargie de 50 ms de chaque côté, et la ligne d'état
dit combien de trous et quelle durée, en orange. Aucun pic R n'est pris dans
le trou ni dans ses marges, tout intervalle RR qui le traverse est exclu de
la fréquence cardiaque et de la VFC, et l'onglet Breathing n'y cherche aucune
respiration. Plus de détails dans le [guide](USER_GUIDE.md) (*Missing
samples*, en anglais).

## Pas de pics, ou beaucoup trop

- Vérifiez la fréquence d'échantillonnage affichée avec le nom du canal dans
  l'en-tête (modifiable dans Settings) : une fréquence fausse décale toutes
  les fenêtres de la détection.
- Vérifiez le canal (voir plus haut) : une entrée vide ne montre que le
  bruit de quelques pas du convertisseur.
- Les cœurs lents (sous ~450 bpm : anesthésie profonde, bradycardie) sont
  bien détectés depuis la version 7.5. Un rythme lent reste aussi dans la
  fréquence cardiaque et la VFC : Max RR n'a plus de borne par défaut depuis
  la version 7.6.
- Longs passages plats ou saturés : marquez-les comme bruit (**Mark noise**),
  puis relancez **Detect peaks**.

## Remettre les réglages à zéro

Les réglages sont dans votre dossier personnel, un fichier chacun, et
peuvent être supprimés application fermée : `~/.ecg_qt_prefs.json`
(apparence), `~/.ecg_marker_prefs.json`, `~/.ecg_analyze_all.json`,
`~/.ecg_channel_choice.json`, `~/.ecg_prism_template.json`,
`~/.ecg_segment_templates.json`, `~/.ecg_wave_template.json`,
`~/.ecg_ml_detector.json` / `.skops` (détecteur entraîné) et le dossier
`~/.ecg_sessions` (sessions enregistrées, registre de cohorte et journal :
gardez-le si vous voulez retrouver vos sessions).
