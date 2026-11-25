from dataclasses import dataclass

from .models import Draft


SERIES = "pop-history"
NAME = "Pop History in 30 Seconds"
FRENCH_NAME = "L’histoire de la pop en 30 secondes"


@dataclass(frozen=True)
class Episode:
    beat: str
    subject: str
    sources: tuple[str, ...]
    english: tuple[str, ...]
    french: tuple[str, ...]

    def draft(self, language):
        title, *scenes = self.french if language == "fr" else self.english
        series = FRENCH_NAME if language == "fr" else NAME
        label = "Page de fans non officielle" if language == "fr" else "Unofficial fan commentary"
        return Draft(
            title=title, scenes=scenes,
            caption="\n\n".join((series, " ".join(scenes[1:]), label, "\n".join(self.sources))),
            hashtags=["#" + self.subject.replace(" ", ""), "#PopHistory", "#Shorts"],
        )


EPISODES = {
    "pop-history-mj-motown25": Episode(
        "michael-jackson", "Michael Jackson",
        ("https://ttabvue.uspto.gov/ttabvue/ttabvue-91212921-OPP-8.pdf",),
        ("Michael Jackson Turned a Motown Reunion Into a Solo Moment",
         "A reunion show became the launchpad for Michael Jackson’s most famous move.",
         "In 1983, Motown marked its twenty-fifth anniversary with a television special.",
         "Michael performed with his brothers, then took the stage alone for Billie Jean.",
         "One foot glides back while the other plants. The illusion makes a backward step look like floating.",
         "The reunion was the setup. The solo gave a new generation its own Michael Jackson moment."),
        ("Michael Jackson a marqué l’histoire lors des 25 ans de Motown",
         "Une soirée de retrouvailles a révélé le pas le plus célèbre de Michael Jackson.",
         "En 1983, Motown célèbre ses vingt-cinq ans avec une émission spéciale.",
         "Michael chante avec ses frères, puis revient seul pour interpréter Billie Jean.",
         "Un pied glisse en arrière pendant que l’autre prend appui. C’est l’illusion du moonwalk.",
         "La réunion rappelle son passé. Ce passage en solo donne à la soirée son image la plus mémorable."),
    ),
    "pop-history-elton-troubadour": Episode(
        "celebrity", "Elton John",
        ("https://www.eltonjohn.com/stories/troubadour-50",),
        ("Elton John’s US Debut Fit Inside a 300-Seat Club",
         "Elton John’s American debut fit inside a room with about three hundred seats.",
         "August 1970. He arrives from London with bassist Dee Murray and drummer Nigel Olsson.",
         "Neil Diamond introduces the band at the Troubadour in Los Angeles.",
         "A few days later, appearances at the same club have already put them in front of future collaborators.",
         "The size of the room is the surprise. The connections made inside it mattered far more."),
        ("Elton John a débuté aux États-Unis dans une salle de 300 places",
         "Pour ses débuts américains, Elton John joue devant une salle d’environ trois cents places.",
         "Août 1970. Il arrive de Londres avec le bassiste Dee Murray et le batteur Nigel Olsson.",
         "Neil Diamond présente le groupe au Troubadour, à Los Angeles.",
         "En quelques jours dans ce même club, le groupe rencontre de futurs collaborateurs.",
         "Le contraste fait l’histoire. Une petite scène peut devenir un grand point de rencontre."),
    ),
    "pop-history-bts-hot100": Episode(
        "k-pop", "BTS",
        ("https://www.korea.net/NewsFocus/Culture/view?articleId=189278",
         "https://www.billboard.com/charts/hot-100/2020-09-05/"),
        ("BTS’s ‘Dynamite’ Didn’t Climb to No. 1. It Started There.",
         "BTS skipped the climb. Dynamite entered America’s biggest singles chart at number one.",
         "The chart was the Billboard Hot One Hundred, and the year was 2020.",
         "It was the first number one on that chart by a South Korean act.",
         "A debut measures what happens in the opening week. The audience was there from the start.",
         "That’s the detail that makes the chart entry stand out, even before you count the weeks that followed."),
        ("BTS a débuté directement en tête du Hot 100 avec Dynamite",
         "Dynamite, de BTS, arrive directement à la première place du grand classement américain des singles.",
         "C’est le Hot 100 de Billboard, et nous sommes en 2020.",
         "C’est la première fois qu’un artiste sud-coréen atteint la tête de ce classement.",
         "Le mot « début » compte. Le public répond présent dès la première semaine.",
         "Ce départ au sommet est déjà un moment d’histoire, avant même les semaines qui suivent."),
    ),
    "pop-history-elton-dodger": Episode(
        "celebrity", "Elton John",
        ("https://www.eltonjohn.com/stories/do-you-remember-dodger-stadium",
         "https://www.eltonjohn.com/stories/troubadour-50"),
        ("Elton John Went From a 300-Seat Club to Dodger Stadium",
         "Five years changed the scale of Elton John’s shows in Los Angeles.",
         "His American debut was in a club with about three hundred seats.",
         "By October 1975, he was playing two shows at Dodger Stadium, in the same city.",
         "His official site puts combined attendance at a hundred and ten thousand.",
         "Think about that distance in rooms. One was a club you could cross. The next was a baseball stadium."),
        ("Elton John est passé d’un petit club au Dodger Stadium",
         "Cinq ans ont changé l’échelle des concerts d’Elton John à Los Angeles.",
         "Pour ses débuts américains, il joue dans un club d’environ trois cents places.",
         "En octobre 1975, il donne deux concerts au Dodger Stadium, dans la même ville.",
         "Son site officiel indique que les deux dates réunissent cent dix mille personnes.",
         "Ce qui frappe, c’est le changement de décor. Un petit club, puis un stade de baseball."),
    ),
    "pop-history-blackpink-coachella": Episode(
        "k-pop", "BLACKPINK",
        ("https://yg-life.com/archives/180679?lang=en", "https://yg-life.com/archives/183239?lang=en"),
        ("BLACKPINK Took Four Years to Go From Coachella Debut to Headliner",
         "Look at two Coachella lineups, four years apart. BLACKPINK’s place on the bill tells a story.",
         "In 2019, they became the first K-pop girl group to play the California festival.",
         "In 2023, they returned as the festival’s first K-pop headliner.",
         "Their booking had gone from a festival first to one of the names drawing the crowd.",
         "Those two posters capture the shift in a way one streaming number never could."),
        ("BLACKPINK a mis quatre ans à passer en tête d’affiche à Coachella",
         "Deux affiches de Coachella, à quatre ans d’intervalle, racontent l’ascension de BLACKPINK.",
         "En 2019, c’est le premier groupe féminin de K-pop à jouer dans ce festival californien.",
         "En 2023, le groupe revient en première tête d’affiche de K-pop du festival.",
         "Le groupe passe d’une première historique à l’un des noms qui attirent le public.",
         "Ces deux affiches donnent une mesure concrète du chemin parcouru."),
    ),
}
