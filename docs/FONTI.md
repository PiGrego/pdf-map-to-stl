# Fonti

Le guide e gli studi su cui si basano le scelte tattili del progetto. Ogni riga dice che cosa ne
abbiamo preso. Prima di cambiare qualcosa che si sente con le dita, si guarda qui; se manca, si
cerca una fonte e la si aggiunge.

Le linee guida sono già provate con persone cieche, spesso per anni: una scelta che ne segue una si può
fare. La nostra tavoletta nel suo insieme, invece, è provata solo quando un lettore cieco l'ha toccata.

Di queste guide ci sono i link, non le copie: sono dei loro autori. Le specifiche delle mappe da
orienteering, che si possono ridistribuire, sono in [specifications](specifications/README.md).

## Guide

| Guida | Che cosa ci serve | Letta |
|---|---|---|
| [BANA, Guidelines and Standards for Tactile Graphics](https://www.brailleauthority.org/tg/web-manual/tgmanual.html) (Nord America, 2010; c'è un'[edizione 2022](https://www.brailleauthority.org/tg/)) | 3 mm fra una cosa e l'altra (8.5.3); al massimo 5 texture (3.2.2); simboli da 6 mm in su (3.4.3.11); aree da 6 x 6 mm (3.4.3.1); niente cornici (2.5, 3.7.2); "tu sei qui" è il simbolo più evidente (8.5.6); **nord: una freccia con la N può andare, una linea lungo il lato nord è più utile** (8.5.8); legenda prima della mappa (8.5.9) | unità 1-8 |
| [In-VisIBLe, linee guida per modelli 3D](https://site.unibo.it/invisible-eplus/en/resources/in-visible-guidelines-for-the-realization-of-3d-models.pdf) (Università di Bologna, Museo Omero e altri) | semplificare; niente riquadro intorno alla mappa; indicare il nord; titolo, legenda e "io sono qui"; al massimo 5 texture; Braille stampato in piedi o inclinato, perché in piano viene poco chiaro | capitolo 1, parti del 2 |
| [Tactile Wayside Map Guidelines](https://www.npshistory.com/publications/interpretation/hfc/tactile-map-guidelines-2008.pdf) (parchi nazionali USA, 2008) | freccia del nord in rilievo con la parola in Braille vicino e niente altro intorno; scritte in Braille a 9,5 mm da ciò che non le riguarda; simboli alti almeno 0,635 mm | tutta |
| [Linee guida LVE](https://www.mobilitaautonoma.org/documenti/Linee%20Guida%20LVE%20%28Ed.%2020%20-%202023%2003%2006%20-%20Ita%29.pdf) (INMACI, 20ª edizione, 2023): il riferimento italiano, sulle mappe installate in edifici e strade | il meno possibile: ogni segno non essenziale è un peso (8, p. 84); spazi che non servono del tutto lisci, niente campiture a rilievo (p. 85); niente cornice a rilievo, **niente segni incavati** (p. 87); **"Sei qui": uno solo, cupola da 12 mm alta almeno 1,2, che si trova incrociando due linee sottili a rilievo sul margine, sui due lati più vicini** (p. 83, 89); **scala: rettangolo rigato 16 x 14 mm, righe da 2 mm** (p. 89, 93); freccia: una riga a puntini con la punta, mai una figura piena (p. 87); simboli troppo grandi sono più difficili, come quelli troppo piccoli (p. 90); scritte anche in rilievo, perché circa l'80 % dei ciechi non legge il Braille (p. 81, 87): maiuscole Verdana da 10 mm, con alcune lettere ridisegnate (p. 88) | capitolo 8 e tavola dei simboli |
| ISO 19028:2016 e ISO 24508:2019, solo le [anteprime](https://webstore.ansi.org/preview-pages/ISO/preview_ISO+19028-2016.pdf) [pubbliche](https://cdn.standards.iteh.ai/samples/69767/e9c6437d6f434a599f4b79dfb4499947/ISO-24508-2019.pdf) (gli standard sono a pagamento) | poche informazioni; nord e scala solo se servono; punto di partenza: punto grande o triangolo; di solito non si dice quanti gradini ha una scala; simboli da 10 mm, linee 0,5-3 mm con i fianchi inclinati o tondi, spigoli smussati | parti delle anteprime |
| [Touch Mapper](https://touch-mapper.org/en/help) (mappe 3D da OpenStreetMap) | un cono per il posto scelto; l'angolo nord-est segnato; strato da 0,25-0,3 mm | pagina di aiuto |
| [Touch Mapper, mappe in più parti](https://tactiles.eu/?p=4122) (Tactiles.eu) | una mappa più grande del piatto si stampa in più parti e si incolla su una base; nessuna regola per allinearle | pagina |
| Stampa in più pezzi: guide sui giunti ([Formlabs](https://formlabs.com/blog/how-to-3d-print-interlocking-joints/), [3DPrinterly](https://3dprinterly.com/how-to-3d-print-connecting-joints-interlocking-parts/)) e [la farfalla dei falegnami](https://en.wikipedia.org/wiki/Butterfly_joint) | la chiavetta a farfalla (due code di rondine unite dalla parte stretta) tiene uniti due pezzi; fianchi tra 8 e 15 gradi; il gioco si prova sulla propria stampante | pagine |
| Gioco e ponti per FDM: [CCI Digital Fabrication Lab](https://wiki.cci.arts.ac.uk/books/digital-fabrication-lab/page/design-the-clearance-and-tolerance), [Hubs](https://www.hubs.com/knowledge-base/how-design-parts-fdm-3d-printing/), [Sovol](https://sovol3d.com/blogs/news/3d-printing-bridges-how-to-improve-bridging-without-supports) | gioco di circa 0,2 mm per lato per allineare, 0,15-0,2 su stampanti precise, 0 di solito troppo stretto; un ponte fino a 5-10 mm si stampa senza supporti | pagine |

## Studi

| Studio | Che cosa ci serve | Letto |
|---|---|---|
| [Rassegna sulle mappe tattili per orientarsi negli edifici](https://infodesign.emnuvens.com.br/infodesign/article/download/1246/806/5412) (InfoDesign, 2026); raccoglie Edman 1992, Jehoel 2007, James 1982, ISO 19028 e altri | altezze: aree 0,5-1 mm, linee 1 mm, simboli 1,5 mm (James); le aree più basse, i simboli più alti (Edman); **per far spiccare un simbolo servono 3 mm in più** (Edman); **simboli: da 4,7 mm si leggono bene, oltre 7,1 non migliorano** (Jehoel), 6 mm (BANA), 10 mm (ISO 19028); linee al massimo 1,9 mm, più larghe sembrano due (Jehoel); aree con texture da 13 mm (Edman); **puntini più larghi di 2 mm o più stretti di 0,7, per non confonderli col Braille**; "tu sei qui" è la prima voce della legenda (Edman, ISO 19028) | le parti su simboli e misure |
| [Altezze diverse per avvicinare i simboli](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0264564) (PLOS ONE, 2022), 30 persone cieche, mappe stampate in 3D | **aree 0,56 mm, linee 1,12, simboli 1,68**, quasi i multipli di 0,6; compiti non risolti 83 con altezze uguali, 3 con altezze diverse; con altezze diverse la distanza fra le cose può scendere da 3 a 1 mm; più una cosa è grande, meno deve essere alta; i punti si perdono dentro le texture; contorni da 1 mm | le parti su altezze, distanze e risultati |
| [Mappe e icone 3D provate sul campo](https://arxiv.org/html/2501.09204v1) (Monash, 2019/2025), 10 persone cieche o ipovedenti | poche cose; sentieri di 7 mm troppo stretti per alcuni; sulla mappa piccola le strade incavate non si sentivano; laghi incavati molto chiari; il loro "tu sei qui" è stato difficile per 4 su 7 | tutto |
| [Rassegna delle linee guida per le mappe tattili](https://pzn.org.pl/wp-content/uploads/2024/08/Wabinski-J.-Moscicka-A.-Touya-G.-Guidelines-for-Standardizing-the-Design-of-Tactile-Maps-A-Review-of-Research-and-Best-Practice.pdf) (Wabiński, Mościcka, Touya, Cartographic Journal 2022) | altezze: Braille 0,5, linee e aree 1, punti 1,5 mm; almeno 0,5 mm fra due livelli, al massimo 5 livelli; **un simbolo isolato non deve somigliare ai segni di una texture, neanche di un'altra misura**; segno per l'orientamento: angolo in alto a destra o linea lungo il lato nord; freccia con asta da 20 mm, non piena; la data sulla mappa; le fonti non sono d'accordo sulla cornice | il testo (le tavole dei simboli sono immagini) |
| [Matsumori, Doi, Fujimoto, puntini nelle mappe tattili di guida](https://www.jstage.jst.go.jp/article/jjske/13/2/13_419/_article/-char/en) (*Transactions of Japan Society of Kansei Engineering* 13(2), 2014) | **due motivi a puntini si distinguono bene quando la distanza fra i puntini differisce di più di 4 mm per i ciechi** (5 per i vedenti): spiega perché prato e bosco si confondevano (1 contro 3 mm) | il riassunto |
| [Guida "tactile-graphics", Braille](https://github.com/tactile-graphics/guides/wiki/Braille) (Jim Allan) | Braille di 0,5 mm stampato in 3 strati: "una pila di frittelle" i cui bordi frenano il dito; un puntino più basso si legge meglio | la pagina |
| [braille3d.com, stampare il Braille a casa](https://braille3d.com/beginners-guide-to-3d-printing-braille-at-home/) (Adilovic, 2026) | strati sottili (0,10-0,15 mm), pareti lente, ventola al massimo, PLA: la guida alla stampa | la pagina |
| [ADA 2010, capitolo 7](https://www.access-board.gov/ada/chapter/ch07) (USA) | lettere in rilievo maiuscole, niente forme insolite | 703.2 |
| [TactIcons](https://arxiv.org/html/2407.20674v1) (Monash, 2024), icone 3D di circa 20 mm | alcune icone si riconoscono senza legenda; fra quelle provate c'è la scala a gradini; spessore almeno 2 mm, punte smussate | in parte, da un riassunto: i numeri non sono verificati |

## Dove ci scostiamo dalle fonti

| Che cosa | Noi | Le fonti |
|---|---|---|
| alberi | cupola larga 2,5 mm | un simbolo si legge bene da 4,7 mm (Jehoel), 6 (BANA); così larghi coprirebbero i viali |
| puntini del verde | cupolette 1,2 mm alla base e 0,8 in cima, ogni 1,6 ("puntini sferici non cilindrici", 6 dicembre 2026: larghi 0,8 uscivano cilindri) | più di 2 o meno di 0,7, per non confonderli col Braille; spazi lisci (LVE); gli alberi non devono somigliare ai puntini (rassegna 2022) |
| bosco | i puntini del prato con sopra le cupole degli alberi, una ogni 6 mm ("è piaciuto", 5 dicembre 2026) | un simbolo isolato non deve somigliare ai segni di una texture (rassegna 2022): qui è voluto, "tante cupole" vuol dire bosco |
| edifici | un solco a labirinto largo 0,4 mm sulla cima (scelta di Gregorio, 5 dicembre 2026) | al massimo 5 texture (BANA, In-VisIBLe): sono 6; niente segni incavati (LVE) |
| nord | una rosa dei venti: una croce con la punta di freccia aperta e la n (la chiedono i lettori) | nessuna regola trovata sulla rosa; freccia mai piena (LVE, BANA) |
| fine della mappa | una linea bassa dove la mappa tocca i margini (la chiedono i lettori) | niente cornice (BANA, In-VisIBLe, LVE); le fonti non sono d'accordo (rassegna 2022) |
| "Dove sono io" | cono largo 6 mm con la punta tonda, nessun segno sul margine | cupola da 12 mm e due linee sul margine (LVE); 10 mm (ISO); oltre 7,1 mm non migliora (Jehoel) |
| acqua | incavata di 0,6 mm | niente incavi (LVE); laghi incavati molto chiari (Monash) |
| freccia del nord (facoltativa, non quella di partenza) | piena | mai piena (LVE, BANA) |
| lettere in rilievo | 10 mm, come la LVE | almeno 15 mm (ISO 24508), 16-51 sui cartelli (ADA, USA) |
| muri, edifici e ostacoli | alti uguali (1,2 mm), distinti dalla superficie | i punti e le linee più alti delle aree (Edman) |

## Da procurare

Non siamo riusciti a leggerle, e servirebbero.

| Che cosa | Perché | Dove |
|---|---|---|
| ISO 19028:2016 e ISO 24508:2019, testo intero | le misure che le anteprime non mostrano | a pagamento: non si possono copiare qui; bastano le fonti sopra |
| BANA, edizione 2022 | l'edizione nuova della prima guida | [brailleauthority.org](https://www.brailleauthority.org/tg/) (PDF gratuito) |
| P. Edman, *Tactile Graphics*, 1992 | è citata da tutte | biblioteca |
| J. Gual e altri, simboli a volume stampati in 3D | quali forme (cono, piramide, cubo...) si confondono meno | chiederla agli autori |
| Istituto Cavazza e Museo Tolomeo, Bologna: [mappa tattile dei portici](https://portici.comune.bologna.it/en/node/320) (2026) | stessa città, stessi portici: come li hanno resi al tatto; le pagine non lo dicono | da vedere, se si vuole |

## Che cosa ne abbiamo fatto

| Scelta | Regolazione | Fonte |
|---|---|---|
| Altezze: strada 0, acqua -0,6, poi 0,6 (ci si cammina) e 1,2 (non si passa); niente di più alto, tranne "dove sono io". Multipli di 0,6, l'altezza del Braille | `class.*.height_mm` | PLOS ONE 2022, James |
| 1 mm libero da texture intorno agli alberi | `generalize.object_clear_mm` | PLOS ONE 2022 |
| "Dove sono io": cono largo 6 mm, 3 mm più alto degli edifici, 3 mm liberi da texture intorno, prima voce della legenda | `position.pin_*`, `clear_mm` | BANA, Jehoel, Edman, Touch Mapper |
| Nord: una linea lungo il lato nord (semplice); anche freccia con una n | `features.north_style` | BANA, parchi USA |
| Nord di partenza: una rosa dei venti, stella a 8 punte con una metà alta e una più bassa in ogni punta e una N in lettere sulla punta del nord, come la rosa di un plastico tattile in bronzo già provato. È una figura piena: la LVE vuole le frecce fatte di righe | `features.north_style`, `features.rose_points` | lettori ciechi, 5 dicembre 2026 ("una rosa dei venti"); Gregorio, 6 dicembre 2026 ("facciamola come quella in foto che è testata") |
| Niente bordo in rilievo dove la mappa è tagliata | `generalize.border_at_map_edge` | BANA, In-VisIBLe |
| Verde e portici sotto i 3 x 3 mm uniti a ciò che hanno intorno (BANA dice 6 x 6: 6 era troppo, si regola in "Regola"); edifici, ostacoli e acqua restano sempre | `generalize.join_small_mm` | BANA, scelta del progetto |
| Le strade restano il livello più basso: non si aggiunge un livello, semmai si abbassano gli altri | | scelta del progetto, 1 dicembre 2026 |
| Portici in rilievo e lisci: le loro strisce sono larghe 5-6 mm, troppo strette per una texture | `class.canopy.texture` | Edman (aree con texture da 13 mm); scelta dell'utente, 2 dicembre 2026 |
| Ostacoli a righe incrociate ogni 2,5 mm, e le parti strette alte come l'ostacolo: con le righe oblique ogni 2 mm le code e le strisce strette restavano più basse, come buchi (misura sulle 8 mappe: le zone a più di 1 mm da una riga passano dall'1,3 % allo 0,3 %) | `class.forbidden.texture`, `generalize.fill_narrow_parts` | richiesta dell'utente, 2 dicembre 2026; la guida dice righe oblique |
| Motivi con il bordo smussato per ciò che cresce (verde, bosco, acqua) e netto per ciò che è costruito (ostacoli, quadratini, righe): un'altra differenza al tatto. Una regolazione per ogni motivo | `texture.NOME.edge`, "Bordo del motivo" in "Regola" | LaMotte e Srinivasan 1987 (i bordi netti stimolano di più); simboli stampati in 3D, British Library 2018 (chi preferisce gli angoli netti, chi no); richiesta dell'utente, 2 dicembre 2026. Le cupolette del verde restano molto più piccole e basse degli alberi (rassegna 2022: un simbolo isolato non deve somigliare alla texture) |
| Scritte anche, o solo, in lettere maiuscole in rilievo, da 10 mm, con le lettere ridisegnate come chiede la guida italiana; nella pagina, "Scritte" | `[letters]` | LVE p. 81, 88; ISO 24508; ADA |
| Scale a righe basse (0,6 mm: ci si cammina), una riga per gradino, alla distanza della mappa (circa 3 mm a 1:1000), su strada piatta. Riconosciute dai gradini sottili tra i due lati della scala. Il 29 novembre credevamo che le scale diventassero muri: erano invece le tacche delle scarpate; le scale vere erano strada piatta, senza segno | `class.stairs`, `recognition.stairs_*` | LVE (rettangolo rigato); scelta dell'utente, 3 dicembre 2026 |
| Scarpate senza tacche: resta solo la linea, alta come un muro. Le tacche (righine corte che toccano la linea da un solo capo) al tatto sembrerebbero scale. Si riaccendono in "Regola": tornano in rilievo, alte come i muri | `class.cliff_tags`, `recognition.cliff_tags_*` | nessuna fonte trovata; scelta dell'utente, 3 dicembre 2026 |
| Stampa: ogni misura segue l'ugello e lo strato. In rilievo (puntini, bordi, nodi) e spazi fra loro almeno due ugelli (0,8 mm); righe almeno una traccia (0,45 mm con l'ugello 0,4), con un nodo dove si incrociano; solchi almeno un ugello (0,4); ogni altezza è un numero intero di strati (0,12 mm); ogni cupola tagliata piatta dove è larga due ugelli, perché l'ultimo strato non faccia la punta; spigoli smussati di due strati | `[print]` | Gregorio, 5 dicembre 2026 ("con un nozzle 0.4 meglio non scendere sotto features 0.8"; "si riduce l'effetto se uso layer sottili (0.12 mm)"; "per il vietato va bene scendere a 0.45 ... aggiungendo un nodo"; portici "0.8 distanti 0.8 ... profonde 0.4 almeno"); ISO 19028 e 24508 (spigoli smussati); guida tactile-graphics; braille3d.com |
| Braille: la cupola standard tagliata dove è larga 0,8 mm, alta circa 0,48 (4 strati) | `braille.dot_shape`, `[print] cut_domes` | lettori ciechi: "hanno apprezzato quello più basso perché aveva meno spikes"; rassegna 2022 (Braille 0,5) |
| Prato e bosco: gli stessi puntini, e sul bosco le cupole degli alberi ogni 6 mm | `class.forest.domes_mm` | Matsumori 2014 (i puntini di prima differivano di 2 mm, sotto la soglia di 4); idea di Gregorio, 5 dicembre 2026 |
| Portici a righe lungo il bordo, 0,6 mm ogni 1,2, alte 0,6. I lettori chiedevano invece una superficie ruvida a puntini fittissimi, al livello della strada e senza righe: con l'ugello 0,4 puntini più fitti di quelli del prato non si stampano | `texture.concentric` | Gregorio, 6 dicembre 2026; lettori ciechi, 6 dicembre 2026 (`feedback/`) |
| Niente bordo intorno a prato e bosco | `class.open_land.border_mm`, `class.forest.border_mm` | lettori ciechi, 6 dicembre 2026 ("passando il dito ... inizia a passare l'erba") |
| Le texture arrivano fino al bordo della loro area, con o senza bordo in rilievo | `generalize.texture_to_edge` | Gregorio, 5 dicembre 2026 |
| Siepe: una fila di cupolette che si toccano; muro liscio | `class.hedge` | nessuna regola trovata; le linee si distinguono per come sono fatte (Esri) |
| Vegetazione che non si passa: righe incrociate larghe e tonde; ostacoli dell'uomo: sottili e nette | `class.forbidden_plants` | LaMotte e Srinivasan (bordi netti e tondi); richiesta del 5 dicembre 2026 |
| Lettere in rilievo senza grazie: la I è un'asta sola | `letters.style` | lettori ciechi, 5 dicembre 2026; ADA (niente forme insolite) |
| Pezzi uniti da chiavette a farfalla stampate a parte, in incavi sotto la tavoletta a cavallo dei tagli (2 per lato): 16 mm, larghe 10 alle estremità e 6 in mezzo (fianchi a circa 14 gradi), incavi profondi 0,6 (sotto l'acqua restano 0,6 mm), chiavette 0,1 mm più piccole su ogni lato e spesse 0,48, mai sotto il Braille o sui nomi incisi. Il ponte sopra l'incavo è largo al massimo 10 mm | `pieces.keys`, `pieces.key_*` | Gregorio, 7 dicembre 2026 ("il top sarebbe una feature negativa tra pezzi, e poi stampo la "chiavetta" che li collega"; "basterebbe un incavo di 0.6"; "un decimo di millimetro va bene"); falegnami (farfalla, 8-15 gradi); le guide FDM dicono 0,15-0,2 di gioco; provate da Gregorio sulla sua stampante: "0.1 va bene, la chiavetta forza un pochino". Con un'altra stampante, se non entrano, si alza `pieces.key_gap_mm` |
| Sulle tavolette grandi (da 250 mm) titolo, nord, scala, coordinate e QR code in un riquadro in un angolo (di partenza in alto a sinistra; se lì c'è un punto, il prossimo angolo libero), la mappa su tutto il resto; una linea bassa dove il riquadro tocca la mappa. Sulle più strette le strisce di prima | `info.*` | Gregorio, 8 dicembre 2026 ("occupasse un riquadro, perchè sennò nelle mappe grandi sprechiamo un sacco di spazio"); rassegna 2022 (titolo e simili raggruppati, di solito in alto a sinistra; una legenda sulla mappa chiusa da linee che la separano dal contenuto); parchi USA 2008 (la legenda dentro una linea in rilievo). La "niente cornice" di BANA, In-VisIBLe e LVE è intorno a tutta la mappa, non a un riquadro dentro |
