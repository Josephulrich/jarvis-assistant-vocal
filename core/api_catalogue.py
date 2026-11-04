"""Services en ligne sans cle, decrits ici plutot qu'un outil par API (voir core/api_connecteur.py).

Le modele voit un seul outil, interroger_api. Une entree dit ou aller et quoi garder :
  url      : adresse ; {q} = recherche, {lat}/{lon} = lieu cherche, {annee} et {annee_passee} = annees
  ex       : exemple de recherche (sert aux tests reels, tests/verifier_api.py)
  liste    : chemin vers les resultats dans la reponse (ex. « data », « message.items »)
  champs   : ce qu'on garde de chaque resultat (chemins pointes)
  secours  : services a proposer si celui-ci tombe
  format   : json (defaut), texte ou atom
  corps    : gabarit JSON pour un POST
  identite : la recherche t'identifie (mail, pseudo) : refusee en mode anonyme
  cle_404  : un 404 veut dire « rien trouve », pas « API morte »
"""


def _s(ident, nom, theme, url, ex="", liste="", champs=(), secours=(), **options):
    return ident, {"nom": nom, "theme": theme, "url": url, "ex": ex, "liste": liste,
                   "champs": champs, "secours": secours, **options}


SERVICES = dict([
    # ------------------------------------------------------------ anime et manga
    _s("anime_jikan", "Jikan", "anime : fiche MyAnimeList, resume", "https://api.jikan.moe/v4/anime?q={q}&limit=3&sfw=true", "fullmetal alchemist",
       "data", ("title", "score", "episodes", "year", "status", "synopsis"), ("anime", "anime_kitsu")),
    _s("anime_saison", "Jikan", "animes de la saison en cours", "https://api.jikan.moe/v4/seasons/now?limit=8&sfw=true", "",
       "data", ("title", "score", "episodes"), ("anime", "anime_kitsu")),
    _s("anime_kitsu", "Kitsu", "anime : autre source", "https://kitsu.io/api/edge/anime?filter[text]={q}&page[limit]=3", "naruto",
       "data", ("attributes.canonicalTitle", "attributes.averageRating", "attributes.episodeCount", "attributes.status"), ("anime",)),
    _s("anime", "AniList", "anime : note, episodes, annee", "https://graphql.anilist.co", "bleach", "data.Page.media",
       ("title.romaji", "averageScore", "episodes", "seasonYear", "description"), ("anime_kitsu", "anime_jikan"),
       corps='{"query":"query($q:String){Page(perPage:3){media(search:$q,type:ANIME,sort:SEARCH_MATCH){title{romaji} averageScore episodes seasonYear description(asHtml:false)}}}","variables":{"q":"{q}"}}'),
    _s("manga", "MangaDex", "manga : recherche", "https://api.mangadex.org/manga?title={q}&limit=3", "berserk",
       "data", ("attributes.title.en", "attributes.status", "attributes.year"), ("manga_sorties",), en_tete_outil=True),
    _s("manga_sorties", "MangaUpdates", "manga : series et sorties", "https://api.mangaupdates.com/v1/series/search", "one piece",
       "results", ("record.title", "record.year", "record.bayesian_rating"), ("manga",), corps='{"search":"{q}","perpage":3}'),
    _s("anime_scene", "Trace Moe", "retrouve l'anime depuis l'adresse d'une image", "https://api.trace.moe/search?anilistInfo&url={q}",
       "https://images.plurk.com/32B15UXxymfSMwKGTObY5e.jpg", "result", ("anilist.title.romaji", "episode", "similarity"), ("anime",)),
    _s("ghibli", "Studio Ghibli", "films Ghibli", "https://ghibliapi.vercel.app/films", "",
       "", ("title", "release_date", "director", "rt_score")),
    # ------------------------------------------------------------ series et musique
    _s("series", "TVMaze", "series : statut, note, resume", "https://api.tvmaze.com/search/shows?q={q}", "breaking bad",
       "", ("show.name", "show.status", "show.premiered", "show.rating.average", "show.summary")),
    _s("musique_verifier", "MusicBrainz", "verifie un titre et son artiste", "https://musicbrainz.org/ws/2/recording?query={q}&limit=3&fmt=json", "bohemian rhapsody",
       "recordings", ("title", "artist-credit.0.name", "first-release-date"), ("musique",)),
    _s("musique", "Deezer", "musique : titres et artistes", "https://api.deezer.com/search?q={q}&limit=3", "daft punk",
       "data", ("title", "artist.name", "album.title"), ("musique_itunes",)),
    _s("musique_itunes", "iTunes", "musique : autre source", "https://itunes.apple.com/search?term={q}&limit=3&media=music", "stromae",
       "results", ("trackName", "artistName", "collectionName"), ("musique",)),
    _s("radio", "Radio Browser", "stations de radio en ligne", "https://de1.api.radio-browser.info/json/stations/byname/{q}?limit=5&hidebroken=true", "nostalgie",
       "", ("name", "country", "tags", "url_resolved")),
    _s("paroles", "Lyrics.ovh", "paroles, forme « artiste / titre »", "https://api.lyrics.ovh/v1/{q}", "coldplay/yellow", "", ("lyrics",), cle_404=True, brut=True),
    # ------------------------------------------------------------ jeux
    _s("jeu_prix", "CheapShark", "meilleurs prix d'un jeu PC", "https://www.cheapshark.com/api/1.0/deals?title={q}&pageSize=3", "portal",
       "", ("title", "salePrice", "normalPrice", "storeID")),
    _s("jeux_gratuits", "GamerPower", "jeux offerts en ce moment", "https://www.gamerpower.com/api/giveaways?platform=pc&type=game", "",
       "", ("title", "worth", "end_date", "open_giveaway"), ("jeux_f2p",), limite=6),
    _s("jeux_f2p", "FreeToGame", "jeux gratuits a jouer", "https://www.freetogame.com/api/games?platform=pc&sort-by=popularity", "",
       "", ("title", "genre", "publisher"), ("jeux_gratuits",), limite=6),
    _s("echecs_chesscom", "Chess.com", "statistiques d'un joueur", "https://api.chess.com/pub/player/{q}/stats", "hikaru",
       "", ("chess_rapid.last.rating", "chess_blitz.last.rating", "chess_bullet.last.rating"), ("echecs_lichess",), cle_404=True, identite=True),
    _s("echecs_lichess", "Lichess", "profil d'un joueur", "https://lichess.org/api/user/{q}", "thibault",
       "", ("username", "perfs.blitz.rating", "perfs.rapid.rating", "count.all"), ("echecs_chesscom",), cle_404=True, identite=True),
    _s("quiz", "Open Trivia", "questions de quiz", "https://opentdb.com/api.php?amount=3", "", "results", ("question", "correct_answer")),
    _s("pokemon", "Pokéapi", "fiche d'un Pokémon (nom anglais)", "https://pokeapi.co/api/v2/pokemon/{q}", "pikachu",
       "", ("name", "height", "weight", "types.0.type.name"), cle_404=True),
    _s("carte_magic", "Scryfall", "carte Magic", "https://api.scryfall.com/cards/named?fuzzy={q}", "black lotus",
       "", ("name", "type_line", "oracle_text", "prices.eur"), cle_404=True),
    _s("carte_pokemon", "TCGdex", "cartes Pokémon", "https://api.tcgdex.net/v2/fr/cards?name={q}", "pikachu", "", ("name", "id"), limite=4),
    _s("minecraft", "Minecraft Server Status", "etat d'un serveur Minecraft", "https://api.mcsrvstat.us/3/{q}", "hypixel.net",
       "", ("online", "players.online", "players.max", "version")),
    # ------------------------------------------------------------ livres
    _s("livres", "Open Library", "livres : auteur, annee", "https://openlibrary.org/search.json?q={q}&limit=3&fields=title,author_name,first_publish_year", "dune",
       "docs", ("title", "author_name.0", "first_publish_year"), ("livres_google",)),
    _s("livres_google", "Google Books", "livres : autre source", "https://www.googleapis.com/books/v1/volumes?q={q}&maxResults=3&langRestrict=fr", "victor hugo",
       "items", ("volumeInfo.title", "volumeInfo.authors.0", "volumeInfo.publishedDate"), ("livres",)),
    _s("livres_libres", "Gutendex", "livres libres a lire gratuitement", "https://gutendex.com/books?search={q}", "verne",
       "results", ("title", "authors.0.name", "download_count"), ("livres",), limite=3),
    _s("poesie", "PoetryDB", "poemes anglais", "https://poetrydb.org/title/{q}/title,author", "ozymandias", "", ("title", "author"), limite=3, cle_404=True),
    _s("bible", "Bible API", "verset de la Bible (reference anglaise)", "https://bible-api.com/{q}", "john 3:16", "", ("reference", "text"), cle_404=True),
    _s("coran", "Al Quran Cloud", "verset du Coran, sourate:verset, en français", "https://api.alquran.cloud/v1/ayah/{q}/fr.hamidullah", "2:255", "", ("data.surah.englishName", "data.text")),
    # ------------------------------------------------------------ meteo, air, energie
    _s("meteo_detail", "wttr.in", "meteo d'une ville, secours", "https://wttr.in/{q}?format=j1&lang=fr", "Lyon",
       "", ("current_condition.0.temp_C", "current_condition.0.FeelsLikeC", "current_condition.0.humidity", "current_condition.0.lang_fr.0.value")),
    _s("air", "Open-Meteo Air", "qualite de l'air et UV d'une ville", "https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat}&longitude={lon}&current=european_aqi,pm2_5,pm10,uv_index", "Paris",
       "", ("current.european_aqi", "current.pm2_5", "current.pm10", "current.uv_index")),
    _s("pollen", "Open-Meteo Air", "pollens d'une ville en Europe", "https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat}&longitude={lon}&current=birch_pollen,grass_pollen,olive_pollen,ragweed_pollen&domains=cams_europe", "Marseille",
       "", ("current.birch_pollen", "current.grass_pollen", "current.olive_pollen", "current.ragweed_pollen")),
    _s("mer", "Open-Meteo Marine", "vagues pres d'une ville cotiere", "https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}&current=wave_height,wave_period", "Biarritz",
       "", ("current.wave_height", "current.wave_period")),
    _s("ciel", "7Timer!", "conditions d'observation du ciel", "https://www.7timer.info/bin/api.pl?lon={lon}&lat={lat}&product=astro&output=json", "Toulouse",
       "dataseries", ("timepoint", "cloudcover", "seeing", "transparency"), limite=2),
    _s("soleil", "Sunrise and Sunset", "lever et coucher du soleil, en UTC", "https://api.sunrise-sunset.org/json?lat={lat}&lng={lon}&formatted=0", "Nantes",
       "", ("results.sunrise", "results.sunset", "results.day_length")),
    _s("altitude", "Open Topo Data", "altitude d'une ville", "https://api.opentopodata.org/v1/eudem25m?locations={lat},{lon}", "Grenoble", "results", ("elevation",)),
    _s("tempo", "API Couleur Tempo", "couleur Tempo EDF du jour", "https://www.api-couleur-tempo.fr/api/jourTempo/today", "", "", ("dateJour", "libCouleur")),
    _s("tempo_demain", "API Couleur Tempo", "couleur Tempo EDF de demain", "https://www.api-couleur-tempo.fr/api/jourTempo/tomorrow", "", "", ("dateJour", "libCouleur"), ("tempo",)),
    _s("solaire", "PVGIS", "production annuelle d'1 kWc de panneaux, en kWh", "https://re.jrc.ec.europa.eu/api/v5_2/PVcalc?lat={lat}&lon={lon}&peakpower=1&loss=14&outputformat=json", "Bordeaux",
       "", ("outputs.totals.fixed.E_y", "outputs.totals.fixed.H(i)_y")),
    _s("seismes", "USGS", "derniers seismes forts", "https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&limit=5&orderby=time&minmagnitude=5", "",
       "features", ("properties.place", "properties.mag", "properties.time")),
    # ------------------------------------------------------------ alimentation
    _s("aliment", "Open Food Facts", "produit par code-barres", "https://world.openfoodfacts.org/api/v2/product/{q}.json?fields=product_name,brands,nutriscore_grade,nova_group", "3017620422003",
       "", ("product.product_name", "product.brands", "product.nutriscore_grade", "product.nova_group"), ("aliment_recherche",), cle_404=True),
    _s("aliment_recherche", "Open Food Facts", "produit par son nom", "https://world.openfoodfacts.org/cgi/search.pl?search_terms={q}&json=1&page_size=3&fields=product_name,brands,nutriscore_grade", "nutella",
       "products", ("product_name", "brands", "nutriscore_grade")),
    _s("recette", "TheMealDB", "recettes (nom anglais)", "https://www.themealdb.com/api/json/v1/1/search.php?s={q}", "lasagna",
       "meals", ("strMeal", "strArea", "strInstructions"), limite=2),
    _s("cocktail", "TheCocktailDB", "cocktails", "https://www.thecocktaildb.com/api/json/v1/1/search.php?s={q}", "mojito",
       "drinks", ("strDrink", "strInstructionsFR", "strInstructions", "strIngredient1", "strIngredient2", "strIngredient3"), limite=2),
    # ------------------------------------------------------------ lieux, France
    _s("adresse", "Base Adresse Nationale", "adresses francaises", "https://data.geopf.fr/geocodage/search?q={q}&limit=3", "8 boulevard du port amiens",
       "features", ("properties.label", "properties.context"), ("lieu",)),
    _s("commune", "Geo API", "communes francaises : code postal, population", "https://geo.api.gouv.fr/communes?nom={q}&fields=nom,codesPostaux,population,departement&limit=3", "Rennes",
       "", ("nom", "codesPostaux.0", "population", "departement.nom")),
    _s("lieu", "Nominatim", "lieu dans le monde", "https://nominatim.openstreetmap.org/search?q={q}&format=jsonv2&limit=3", "tour eiffel", "", ("display_name", "lat", "lon"), ("adresse",)),
    _s("heure_ville", "TimeAPI", "heure d'un fuseau, ex. Asia/Tokyo", "https://timeapi.io/api/time/current/zone?timeZone={q}", "Asia/Tokyo", "", ("dateTime", "timeZone", "dayOfWeek")),
    _s("feries", "Nager.Date", "jours feries francais de l'annee", "https://date.nager.at/api/v3/PublicHolidays/{annee}/FR", "", "", ("date", "localName"), limite=14),
    _s("entreprise", "Recherche d'entreprises", "entreprise francaise : SIREN, activite, etat", "https://recherche-entreprises.api.gouv.fr/search?q={q}&per_page=3", "airbus",
       "results", ("nom_complet", "siren", "etat_administratif", "date_creation", "siege.adresse")),
    _s("donnees_publiques", "data.gouv.fr", "jeux de donnees publics francais", "https://www.data.gouv.fr/api/1/datasets/?q={q}&page_size=3", "qualite de l'eau",
       "data", ("title", "organization.name", "page")),
    # ------------------------------------------------------------ argent
    _s("change", "Frankfurter", "taux de change depuis une devise, ex. EUR", "https://api.frankfurter.dev/v1/latest?base={q}&symbols=USD,GBP,CHF,JPY,CAD,XOF", "EUR", "", ("date", "rates"), filtre="majuscules"),
    _s("crypto", "CoinGecko", "prix d'une cryptomonnaie (bitcoin, ethereum)", "https://api.coingecko.com/api/v3/simple/price?ids={q}&vs_currencies=eur,usd", "bitcoin", "", ()),
    # ------------------------------------------------------------ savoir
    _s("wikipedia", "Wikipedia", "resume d'un article (titre exact)", "https://fr.wikipedia.org/api/rest_v1/page/summary/{q}", "Nikola Tesla", "", ("title", "description", "extract"), ("wikipedia_recherche",), cle_404=True, en_tete_outil=True, valeur_max=1500),
    _s("wikipedia_recherche", "Wikipedia", "cherche un article", "https://fr.wikipedia.org/w/rest.php/v1/search/page?q={q}&limit=3", "transistor", "pages", ("title", "description"), en_tete_outil=True),
    _s("wikidata", "Wikidata", "faits verifiables sur un sujet", "https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=fr&uselang=fr&format=json&limit=3", "Marie Curie", "search", ("label", "description")),
    _s("archives", "Internet Archive", "livres, films, sons anciens", "https://archive.org/advancedsearch.php?q={q}&fl[]=title&fl[]=year&fl[]=mediatype&rows=3&output=json", "metropolis", "response.docs", ("title", "year", "mediatype")),
    _s("dictionnaire", "Wiktionnaire", "definition d'un mot francais", "https://fr.wiktionary.org/w/rest.php/v1/search/page?q={q}&limit=2", "résilience", "pages", ("title", "excerpt")),
    _s("synonymes", "Datamuse", "synonymes anglais", "https://api.datamuse.com/words?rel_syn={q}&max=6", "happy", "", ("word",)),
    _s("population", "Banque mondiale", "population d'un pays, code ex. FR", "https://api.worldbank.org/v2/country/{q}/indicator/SP.POP.TOTL?format=json&mrv=1", "FR", "1", ("country.value", "date", "value")),
    _s("nobel", "Nobel Prize", "laureats du prix Nobel", "https://api.nobelprize.org/2.1/laureates?limit=3&name={q}", "curie", "laureates", ("knownName.en", "nobelPrizes.0.awardYear", "nobelPrizes.0.category.en", "nobelPrizes.0.motivation.en")),
    _s("nasa_jour", "NASA", "image astronomique du jour", "https://api.nasa.gov/planetary/apod?api_key=DEMO_KEY", "", "", ("title", "date", "explanation", "url")),
    _s("lancements", "Launch Library 2", "prochains lancements spatiaux", "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=3&mode=list", "", "results", ("name", "net", "pad", "status.name")),
    _s("actu_spatiale", "Spaceflight News", "actualites spatiales", "https://api.spaceflightnewsapi.net/v4/articles/?limit=3", "", "results", ("title", "news_site", "published_at", "url")),
    _s("espece", "iNaturalist", "plante ou animal", "https://api.inaturalist.org/v1/taxa?q={q}&locale=fr&per_page=3", "ours brun", "results", ("preferred_common_name", "name", "rank", "wikipedia_url")),
    # ------------------------------------------------------------ recherche scientifique
    _s("science_arxiv", "arXiv", "publications : physique, maths, informatique", "https://export.arxiv.org/api/query?search_query=all:{q}&max_results=3", "transformer vision", format="atom", secours=("science",)),
    _s("science", "OpenAlex", "catalogue mondial de la recherche", "https://api.openalex.org/works?search={q}&per-page=3", "wireless power transfer", "results", ("title", "publication_year", "cited_by_count", "doi"), ("science_s2", "science_doi")),
    _s("science_recente", "OpenAlex", "publications marquantes de l'annee", "https://api.openalex.org/works?filter=title.search:{q},from_publication_date:{annee_passee}-01-01,type:article&sort=cited_by_count:desc&per-page=3", "power electronics", "results", ("title", "publication_date", "cited_by_count", "doi"), ("science",)),
    _s("science_s2", "Semantic Scholar", "articles et citations", "https://api.semanticscholar.org/graph/v1/paper/search?query={q}&limit=3&fields=title,year,citationCount", "battery degradation", "data", ("title", "year", "citationCount"), ("science",)),
    _s("science_doi", "Crossref", "verifie qu'une reference existe", "https://api.crossref.org/works?query.bibliographic={q}&rows=3", "attention is all you need", "message.items", ("title.0", "published.date-parts.0.0", "DOI"), ("science",)),
    _s("science_sante", "Europe PMC", "litterature en sciences de la vie", "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={q}&format=json&pageSize=3", "pulse oximetry", "resultList.result", ("title", "authorString", "pubYear"), ("science",)),
    _s("calcul_expression", "math.js", "evalue une expression mathematique", "https://api.mathjs.org/v4/?expr={q}", "sqrt(2)*3", format="texte"),
    # ------------------------------------------------------------ developpement
    _s("github", "GitHub", "depots publics", "https://api.github.com/search/repositories?q={q}&per_page=3", "kicad", "items", ("full_name", "stargazers_count", "description")),
    _s("fin_de_vie", "EndOfLife.date", "fin de support d'un logiciel", "https://endoflife.date/api/{q}.json", "python", "", ("cycle", "releaseDate", "eol"), limite=4, cle_404=True),
    _s("failles_paquet", "OSV", "failles connues d'un paquet Python", "https://api.osv.dev/v1/query", "jinja2", "vulns", ("id", "summary", "modified"), limite=4, corps='{"package":{"name":"{q}","ecosystem":"PyPI"}}'),
    _s("failles_exploitees", "CISA KEV", "failles activement exploitees", "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json", "", "vulnerabilities", ("cveID", "vendorProject", "product", "dateAdded"), limite=5),
    _s("npm", "npm", "paquets Node.js", "https://registry.npmjs.org/-/v1/search?text={q}&size=3", "express", "objects", ("package.name", "package.version", "package.description")),
    _s("docker", "Docker Hub", "images Docker", "https://hub.docker.com/v2/search/repositories/?query={q}&page_size=3", "postgres", "results", ("repo_name", "star_count", "short_description")),
    _s("stackoverflow", "Stack Exchange", "questions techniques", "https://api.stackexchange.com/2.3/search/advanced?order=desc&sort=relevance&q={q}&site=stackoverflow&pagesize=3", "kicad python", "items", ("title", "score", "is_answered", "link")),
    _s("hackernews", "Hacker News", "actualite tech", "https://hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=3", "kicad", "hits", ("title", "points", "url")),
    _s("page_web", "Microlink", "titre et resume d'une page", "https://api.microlink.io/?url={q}", "https://example.com", "", ("data.title", "data.description", "data.publisher")),
    # ------------------------------------------------------------ sport, detente
    _s("foot_allemagne", "OpenLigaDB", "matchs de Bundesliga", "https://api.openligadb.de/getmatchdata/bl1", "", "", ("team1.teamName", "team2.teamName", "matchDateTime"), limite=4),
    _s("equipe", "TheSportsDB", "fiche d'une equipe", "https://www.thesportsdb.com/api/v1/json/123/searchteams.php?t={q}", "arsenal", "teams", ("strTeam", "strLeague", "strStadium", "intFormedYear")),
    _s("f1", "Jolpica F1", "prochaine course de F1", "https://api.jolpi.ca/ergast/f1/current/next.json", "", "MRData.RaceTable.Races", ("raceName", "date", "time", "Circuit.circuitName")),
    _s("blague", "JokeAPI", "blague en français", "https://v2.jokeapi.dev/joke/Any?lang=fr&safe-mode", "", "", ("joke", "setup", "delivery")),
    _s("citation", "ZenQuotes", "citation du jour", "https://zenquotes.io/api/today", "", "", ("q", "a"), ("conseil",)),
    _s("conseil", "Advice Slip", "un conseil au hasard", "https://api.adviceslip.com/advice", "", "", ("slip.advice",)),
    _s("activite", "Bored API", "idee d'activite", "https://bored-api.appbrewery.com/random", "", "", ("activity", "type", "participants")),
    _s("star_wars", "SWAPI", "personnages Star Wars", "https://swapi.dev/api/people/?search={q}", "luke", "results", ("name", "birth_year", "height")),
    _s("harry_potter", "PotterDB", "personnages Harry Potter", "https://api.potterdb.com/v1/characters?filter[name_cont]={q}&page[size]=3", "hermione", "data", ("attributes.name", "attributes.house", "attributes.species")),
    _s("rick_morty", "Rick and Morty", "personnages", "https://rickandmortyapi.com/api/character/?name={q}", "rick", "results", ("name", "status", "species"), limite=3, cle_404=True),
    _s("disney", "Disney API", "personnages Disney", "https://api.disneyapi.dev/character?name={q}&pageSize=3", "mickey", "data", ("name", "films.0", "tvShows.0")),
    _s("oeuvres", "Art Institute of Chicago", "oeuvres d'art", "https://api.artic.edu/api/v1/artworks/search?q={q}&limit=3&fields=title,artist_display,date_display", "monet", "data", ("title", "artist_display", "date_display")),
    # ------------------------------------------------------------ securite
    _s("fuite_mail", "XposedOrNot", "cette adresse mail a-t-elle fuite ?", "https://api.xposedornot.com/v1/check-email/{q}", "test@example.com", "", ("breaches",), identite=True, cle_404=True),
    _s("ip_publique", "ipify", "ton adresse IP publique vue de l'exterieur", "https://api.ipify.org?format=json", "", "", ("ip",)),
])

THEMES_COURTS = ("anime", "manga", "series", "musique", "radio", "paroles", "jeux", "echecs", "livres", "meteo", "air",
                 "pollen", "Tempo EDF", "solaire", "seismes", "aliments", "recettes", "adresses", "communes", "entreprises",
                 "change", "crypto", "Wikipedia", "science", "failles", "GitHub", "sport", "blagues")
