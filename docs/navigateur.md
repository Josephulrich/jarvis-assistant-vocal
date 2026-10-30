# Assistance sur ton navigateur Brave

Jarvis peut t'assister pendant que tu surfes sur **ton** Brave : ouvrir un
onglet, resumer/traduire la page active, gerer les onglets, et agir (clic,
scroll, remplir un champ) avec le modèle cloud actif.

C'est distinct de la **reservation** (docs/reservation.md), qui tourne sur un
profil Playwright separe. Ici, c'est ton navigateur.

## Lancer « Brave + Jarvis »

**Automatique** : depuis peu, si tu demandes une action navigateur (« ouvre
YouTube ») **sans** avoir lance Brave, Jarvis le **lance tout seul** (profil dedie
« BraveJarvis », port de debug) puis se connecte. Plus besoin du raccourci a la main.

**Manuel (optionnel)** : tu peux toujours double-cliquer **`Brave + Jarvis.bat`**
(a la racine du projet) pour l'ouvrir a l'avance.

> **Pourquoi un profil dedie ?** Comme Chrome depuis sa version 136, Brave (base
> Chromium) **interdit** le debug a distance sur le profil par defaut, pour la securite.
> Le raccourci ouvre donc un profil Brave dedie « BraveJarvis ». **Connecte-toi
> une fois** aux sites ou tu veux de l'aide (Google, YouTube...) : ca reste
> memorise. Tes mots de passe ne passent jamais par Jarvis.

Si le lancement automatique échoue, Jarvis le signale clairement et propose le
raccourci « Brave + Jarvis » comme solution manuelle.

## Ce que tu peux dire

| Tu dis | Outil |
|---|---|
| « ouvre YouTube », « cherche des tests du Godox TL60 » | `browser_open` (nouvel onglet) |
| « resume cette page », « qu'est-ce qu'ils disent sur les prix », « traduis ca » | `browser_current_page` |
| « quels onglets sont ouverts », « passe sur l'onglet YouTube » | `browser_tabs` |
| « ferme cet onglet », « ferme tous les onglets YouTube » | `browser_close_tabs` (confirmation) |
| « accepte les cookies », « descends aux commentaires », « mets la video en pause » | `browser_interact` |

`browser_open` reste disponible en mode local : le raisonnement demeure dans
Ollama, puis Brave ouvre uniquement le site explicitement demandé. Les noms
usuels (`Netflix`, `YouTube`, `Twitch`...) et les domaines (`netflix.com`) sont
normalisés par le code. Même si un petit modèle choisit par erreur
`ouvrir_application`, Jarvis reroute la demande vers le navigateur.

La section `apps:` de `config.yaml` sert uniquement aux logiciels et jeux lancés
avec `launch_app`; il n'est pas nécessaire d'y ajouter les sites web.

Exemple combine : « Jarvis, resume-moi cette page et note les points importants » ->
il lit l'onglet actif, te resume, et enregistre dans tes notes.

## Securite (ton Brave = tes sessions connectees)

- **Domaines proteges** (`config.yaml -> navigateur.domaines_proteges` : banque,
  impots, sante...) : Jarvis peut **lire** la page si tu le demandes, mais **n'y
  fait aucune action** (clic, saisie). Il te dit de le faire toi-meme.
- **Jamais de mot de passe** saisi. Les champs mot de passe sont ignores.
- **Achat / paiement** : s'il detecte un achat, il s'arrete et te laisse valider.
- **Fermeture d'onglets** : action destructive -> il annonce et attend ton « oui »
  (« Je ferme 4 onglets YouTube, ok ? »). Les actions benignes (scroll, pause)
  sont directes.

## Configuration (`config.yaml`)

```yaml
navigateur:
  cdp_port: 9222
  domaines_proteges:
    - "impots.gouv.fr"
    - "ameli.fr"
    - "labanquepostale.fr"
    - "boursorama.com"
    # ajoute tes banques / sante / administration
```

Ces outils **ne sont pas exposes via MCP** (ils pilotent ton vrai navigateur).
