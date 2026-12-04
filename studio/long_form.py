from dataclasses import dataclass
from textwrap import shorten

from .models import Draft


@dataclass(frozen=True)
class Episode:
    key: str
    subject: str
    sources: tuple[str, ...]
    titles: tuple[str, str]
    narration: tuple[str, str]

    def script(self, language):
        edition = 1 if language == "fr" else 0
        scenes = self.narration[edition].strip().split("\n\n")
        title = self.titles[edition]
        label = "Récit d’archives et commentaire de fans." if edition else "Archive history and fan commentary."
        references = "\n".join(self.sources)
        outline = [shorten(scene.split(". ", 1)[0], width=200) for scene in scenes[::2]][:6]
        draft = Draft(title=title, scenes=outline, caption=f"{title}\n\n{label}\n\n{references}",
                      hashtags=["#FanSignal", "#PopHistory"])
        return draft, scenes


TOM_CRUISE = Episode(
    "archive-tom-cruise-oscar-timeline",
    "Tom Cruise",
    (
        "https://www.oscars.org/oscars/ceremonies/1990",
        "https://www.oscars.org/oscars/ceremonies/1997",
        "https://www.oscars.org/oscars/ceremonies/2000",
        "https://www.oscars.org/oscars/ceremonies/2023",
        "https://www.oscars.org/governors/ceremonies/2025",
        "https://press.oscars.org/news/academy-honor-debbie-allen-tom-cruise-dolly-parton-and-wynn-thomas-2025-governors-awards",
    ),
    ("Tom Cruise’s Four Oscar Nominations Before the Honorary Award",
     "Tom Cruise, quatre nominations avant l’Oscar d’honneur"),
    ("""
In November 2025, Tom Cruise walked onto the Academy’s stage to receive an honorary Oscar. To understand that moment, go all the way back to the first ceremony that put his name in an acting category. The film was Born on the Fourth of July. The year was 1990.

Oliver Stone directed the film, and Cruise played Ron Kovic, a Vietnam veteran who became an antiwar activist. The Academy nominated Cruise for lead actor. The film earned eight nominations and won for directing and editing. Daniel Day Lewis took the lead actor award for My Left Foot.

Seven ceremonies later, Cruise was back in the same category for Jerry Maguire. This time he played a sports agent trying to rebuild his career. Put those two roles side by side. One dramatizes a veteran’s real life. The other puts a fictional agent in a room with a client who refuses to let him coast.

The Academy nominated Jerry Maguire for best picture, and Cuba Gooding Junior won supporting actor for his performance as Rod Tidwell. Cruise’s lead actor category went to Geoffrey Rush for Shine. You can track how differently the Academy recognized two performances in the same film just by reading the categories.

Then came Magnolia. For the 2000 ceremony, Cruise moved from lead to supporting actor. He played Frank T. J. Mackey in Paul Thomas Anderson’s ensemble film. The Academy’s list puts that performance next to Michael Caine’s in The Cider House Rules. Caine won.

Those first three nominations make an interesting watchlist. Try watching the opening stretches of the three films and listening for how each character speaks when he wants something. The characters have different ways of holding a room, and the contrast makes for a better movie night than a list of box office numbers.

The fourth nomination appeared in a category far removed from acting. At the 2023 Oscars, Top Gun: Maverick was up for best picture. Cruise shared the producer nomination with Jerry Bruckheimer, Christopher McQuarrie and David Ellison. The film won the sound award, and Everything Everywhere All at Once took best picture.

That producer credit explains why a count of Cruise’s acting nominations stops at three, even though his competitive Oscar nominations total four before the honorary award. The Academy nominated the producers behind the picture as a whole. It could recognize Cruise’s work on the film through a different part of the ballot.

Finally, look at the heading above his name in the Academy’s 2025 program. The occasion was the Governors Awards, held on November sixteenth. Cruise received an honorary award alongside Debbie Allen and Wynn Thomas. Dolly Parton received the Jean Hersholt Humanitarian Award at the same ceremony.

Read the timeline in order and you get two lead actor nominations, a supporting actor nomination, a best picture nomination as producer and an honorary award. The chronology stretches from a film about a Vietnam veteran to an Academy ceremony thirty-five years later. Each date gives you a different entry point into the work.

For a rewatch, start with whichever of the three nominated performances you know least. Compare it with the role that first made you a fan. Which of those performances would you put at the beginning of the story, and what would somebody learn about Cruise by starting there?
""", """
En novembre 2025, Tom Cruise est monté sur la scène de l’Académie pour recevoir un Oscar d’honneur. Pour comprendre ce moment, remontons à la première cérémonie où son nom est apparu dans une catégorie d’interprétation. Le film s’intitulait Né un quatre juillet. Nous sommes en 1990.

Oliver Stone réalise le film. Cruise incarne Ron Kovic, un vétéran du Vietnam devenu militant contre la guerre. L’Académie le nomme dans la catégorie du meilleur acteur. Le film récolte huit nominations et remporte les prix de la réalisation et du montage. Daniel Day Lewis reçoit le prix d’interprétation pour My Left Foot.

Sept cérémonies plus tard, Cruise retrouve la même catégorie avec Jerry Maguire. Il joue cette fois un agent sportif qui tente de reconstruire sa carrière. Mettez les deux rôles côte à côte. Le premier raconte la vie d’un vétéran. Dans le second, un client pousse son agent à sortir de sa routine.

Jerry Maguire figure aussi parmi les films nommés pour le meilleur film. Cuba Gooding Junior, qui interprète Rod Tidwell, remporte l’Oscar du meilleur second rôle masculin. Geoffrey Rush gagne le prix du meilleur acteur pour Shine. Deux performances du même film trouvent ainsi leur place dans deux catégories différentes.

Puis arrive Magnolia. À la cérémonie de 2000, Cruise passe de la catégorie du meilleur acteur à celle du meilleur second rôle. Il joue Frank T. J. Mackey dans le film choral de Paul Thomas Anderson. Dans cette catégorie, l’Oscar revient à Michael Caine pour L’Œuvre de Dieu, la Part du Diable.

Ces trois premières nominations offrent un parcours de visionnage. Regardez le début de chaque film en écoutant comment le personnage prend la parole quand il veut obtenir quelque chose. Leur façon d’occuper une pièce change d’un film à l’autre. C’est un autre moyen de découvrir le travail d’un acteur qu’un classement au box office.

La quatrième nomination apparaît dans une autre partie du palmarès. Aux Oscars de 2023, Top Gun: Maverick figure parmi les candidats au meilleur film. Cruise partage la nomination des producteurs avec Jerry Bruckheimer, Christopher McQuarrie et David Ellison. Le film remporte l’Oscar du son, et Everything Everywhere All at Once celui du meilleur film.

Ce crédit de producteur explique l’écart entre deux chiffres. Le parcours compte trois nominations pour ses interprétations et quatre nominations aux Oscars en compétition avant la remise de l’Oscar d’honneur. Dans la catégorie du meilleur film, l’Académie cite les producteurs qui portent le projet dans son ensemble.

Reste à lire le programme de l’Académie en 2025. Les Governors Awards ont lieu le seize novembre. Cruise reçoit un prix d’honneur, tout comme Debbie Allen et Wynn Thomas. Au cours de la même soirée, Dolly Parton reçoit le prix humanitaire Jean Hersholt.

Le parcours commence donc par deux nominations comme meilleur acteur. Viennent ensuite un second rôle, une nomination de producteur et un prix d’honneur. Trente-cinq ans séparent la cérémonie de Né un quatre juillet des Governors Awards. Chaque date permet d’aborder sa carrière sous un angle différent.

Pour revoir un de ces films, commencez par celle des trois interprétations nommées que vous connaissez le moins. Comparez-la ensuite au rôle qui vous a fait découvrir Cruise. Par quelle performance commenceriez-vous si vous deviez raconter son parcours à quelqu’un, et que comprendrait cette personne en la regardant en premier ?
"""),
)

TAYLOR_SWIFT = Episode(
    "archive-taylor-swift-four-album-grammys",
    "Taylor Swift",
    (
        "https://www.grammy.com/artists/taylor-swift/15450/",
        "https://www.grammy.com/news/taylor-swift-grammys-timeline-history-evermore-album-of-the-year-folklore-fearless-1989/",
    ),
    ("Taylor Swift’s Four Album of the Year Wins, One Era at a Time",
     "Taylor Swift, quatre albums de l’année et quatre époques"),
    ("""
Try guessing which Taylor Swift album brought her a first Album of the Year Grammy. Now name the three records that followed it. The answers stretch across fourteen years of Grammy ceremonies, and the four albums make more sense as a listening route than as a trophy count. Start with Fearless.

In 2010, the Recording Academy awarded Fearless Album of the Year. It also won Best Country Album that evening. Play Love Story from that record and listen to the way the verses set up a story before the chorus changes its scale. The point of starting here is to hear what survives in the later albums.

The next win came in 2016 with 1989. Swift had moved from the country categories to the pop categories for this album. The Recording Academy awarded it both Album of the Year and Best Pop Vocal Album. She became the first woman to win Album of the Year twice.

Put the early sides of Fearless and 1989 next to each other. The sounds do some of the storytelling. The arrangements frame the voice differently, and the choruses come at you from different directions. Try following the first story each album tells before you skip to the songs everybody already knows.

For the third win, jump to the 2021 Grammy ceremony. The album was Folklore. Its opening song is called The One. It makes an interesting companion to the first tracks on Fearless and 1989. Try listening to all three opening tracks in that order without turning the volume up between them.

Swift performed music from both Folklore and Evermore at that year’s Grammys. The ceremony performance gives you a way to hear how the two records sit next to each other. The Recording Academy’s Album of the Year entry for that year belongs to Folklore. Listen to the other album as a companion to the same moment.

Three years later, the winning record was Midnights. Swift received her fourth Album of the Year Grammy at the 2024 ceremony. The Recording Academy records her as the first artist to reach four wins in the category. If you started with Fearless, you’ve reached the fourth stop on the route.

From here, try reversing the order. Put a track from Midnights next to one from Folklore, then go back to 1989. Pay attention to how close the voice sits in the mix and which sounds get the space around it. Listen again on speakers if you usually use headphones. A different setup can change what stands out.

There’s a useful distinction when people compare these ceremonies. Album of the Year is a category for an album. If you track those specific awards instead of every trophy from each night, the timeline is easy to follow. Fearless in 2010. 1989 in 2016. Folklore in 2021. Midnights in 2024.

The years in that list are ceremony years. Try using them as chapter markers for your own listening session. Start with one album that you know well and one you rarely go back to. Pick a song from each that isn’t the obvious single, play those back to back, and see what changes when you hear them in the same room.

Now imagine a friend has time for just one of the four albums. Pick the one that would give them the clearest first impression of Swift’s work. Then tell them which record to play second. The distance between those two records might be the part of the story you remember.
""", """
Essayez de retrouver l’album qui a offert à Taylor Swift son premier Grammy de l’album de l’année. Pouvez-vous nommer les trois disques qui suivent ? Les réponses couvrent quatorze années de cérémonies. On peut aussi les prendre comme quatre étapes d’une même écoute. La première s’appelle Fearless.

En 2010, la Recording Academy décerne le Grammy de l’album de l’année à Fearless. Le disque remporte aussi le prix du meilleur album country ce soir-là. Écoutez Love Story et suivez la façon dont les couplets installent une histoire avant que le refrain lui donne une autre ampleur.

La deuxième victoire arrive en 2016 avec 1989. Pour ce disque, Taylor Swift est passée des catégories country aux catégories pop. 1989 reçoit le prix de l’album de l’année et celui du meilleur album vocal pop. Swift devient la première femme à gagner deux fois dans la catégorie de l’album de l’année.

Écoutez les premiers morceaux de Fearless et de 1989 l’un après l’autre. Les arrangements laissent une place différente à la voix. Les refrains arrivent par d’autres chemins. Essayez de suivre l’histoire que chaque disque propose d’entrée, avant de passer aux titres que vous connaissez déjà par cœur.

Pour la troisième victoire, rendez-vous à la cérémonie de 2021. Le disque s’appelle Folklore. Son premier titre, The One, se prête bien à la comparaison avec les ouvertures de Fearless et de 1989. Passez les trois morceaux dans cet ordre, sans changer le volume en cours de route.

Lors de la cérémonie, Swift interprète des titres de Folklore et d’Evermore. Sa prestation donne une idée de la façon dont ces deux disques se répondent. Cette année-là, c’est bien Folklore qui figure au palmarès de l’album de l’année. Vous pouvez écouter Evermore pour retrouver une autre facette du même moment.

Trois ans plus tard, l’album gagnant s’appelle Midnights. Swift remporte son quatrième Grammy de l’album de l’année à la cérémonie de 2024. La Recording Academy la présente comme la première artiste à atteindre quatre victoires dans cette catégorie. Si vous êtes parti de Fearless, voilà votre quatrième étape.

Essayez maintenant le trajet dans l’autre sens. Placez un titre de Midnights à côté d’un morceau de Folklore, puis revenez à 1989. Où se trouve la voix dans le mixage et quels sons occupent l’espace autour d’elle ? Si vous écoutez d’habitude au casque, essayez aussi sur des enceintes.

Quand on compare ces cérémonies, il vaut la peine de regarder le nom exact de la catégorie. Le Grammy de l’album de l’année récompense un album. Si l’on suit ce prix dans le palmarès, les repères sont simples. Fearless en 2010, 1989 en 2016, Folklore en 2021 et Midnights en 2024.

Ces dates sont celles des cérémonies. Servez-vous-en comme de titres de chapitres pour créer votre propre parcours. Choisissez un album que vous connaissez et un autre que vous écoutez rarement. Prenez sur chacun un morceau auquel vous ne pensez pas immédiatement. Passez-les à la suite, dans la même pièce.

Imaginez maintenant qu’un ami n’ait le temps d’écouter qu’un de ces quatre disques. Par lequel commenceriez-vous pour lui donner une première idée du travail de Taylor Swift ? Choisissez ensuite le disque que vous lui conseilleriez en deuxième. C’est peut-être le trajet entre les deux qui raconte le mieux cette histoire.
"""),
)

EPISODES = {episode.key: episode for episode in (TOM_CRUISE, TAYLOR_SWIFT)}
