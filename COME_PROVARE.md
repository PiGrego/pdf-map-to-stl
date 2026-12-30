# Come provare Mappe tattili

Mappe tattili trasforma una mappa di orienteering in PDF in una tavoletta tattile da
stampare in 3D, per chi non vede. Grazie di provarlo!

Il programma è in prova. Altezze, texture e bordi di partenza sono una scelta nostra:
si possono cambiare tutti (vedi il punto 3).

Si usa con il mouse oppure solo con la tastiera e lo screen reader.

## 1. Installare (una volta sola)

Serve un computer con Windows e la connessione a internet.

1. Installa Python: nella pagina https://www.python.org/downloads/windows/ scegli il primo
   link "Windows installer (64-bit)" (non "Python install manager"). Nella prima finestra
   dell'installazione spunta "Add python.exe to PATH", poi scegli "Install Now".
2. Scarica il programma: https://github.com/PiGrego/pdf-map-to-stl/archive/refs/heads/main.zip
   (il file `pdf-map-to-stl-main.zip`).
3. Estrai il file ZIP: tasto destro sul file (con la tastiera: Maiusc+F10), "Estrai
   tutto", poi "Estrai". Nella cartella che si apre c'è la cartella del programma,
   `pdf-map-to-stl-main`: aprila.
4. Nella cartella apri `Installa.cmd` (doppio clic, oppure selezionalo e premi Invio).
   Se Windows chiede se vuoi davvero aprirlo, scegli "Esegui" (oppure "Ulteriori
   informazioni" e poi "Esegui comunque"). Può chiederlo anche quando apri "Mappe tattili".
5. Si apre una finestra nera: aspetta qualche minuto, finché scrive "Fatto". Premi un
   tasto per chiuderla. Sul desktop ora c'è l'icona "Mappe tattili".

## 2. Fare una tavoletta

1. Apri "Mappe tattili" dal desktop. Si aprono una finestra nera e una pagina del
   browser. Lascia aperta la finestra nera finché usi il programma; per chiudere il
   programma, chiudi la finestra nera.
2. **Mappa:** scegli la mappa dall'elenco. Ci sono già tre esempi di Bologna: Navile,
   Santa Viola e Casteldebole, mappe del Night-BO (https://nightbo.blogspot.com/). Per
   una mappa tua: "Aggiungi una mappa (PDF)", oppure trascina il PDF sulla pagina. Il PDF deve
   essere disegnato a linee (vettoriale), non un'immagine: altrimenti la pagina lo dice subito.
   **Nome sulla tavoletta:** se lo lasci vuoto è il nome del file.
   **Se della tua zona non c'è una mappa**, creala con il sito gratuito OpenOrienteeringMap (in inglese):
   https://oomap.dna-software.co.uk/. Cerca il posto, fai clic dove vuoi il centro del foglio, apri "Rendering options" e
   accendi "Show driveways" (le strade d'accesso alle case, di partenza spente). Poi premi "Save & get PDF map" e aggiungi
   qui il PDF. Sulla tavoletta c'è solo quello che il sito ha disegnato: controlla che ci sia quello che ti serve.
   **Se la mappa è già tattile**, cioè disegnata per la carta a rilievo, spunta "Mappa già tattile": il nero del
   foglio va in rilievo com'è, alla stessa grandezza, e non serve scegliere altro. Premi "Costruisci".
   Sotto la spunta puoi cambiare l'altezza del rilievo (0,6 mm) e la larghezza minima delle linee (0,8 mm).
3. **Tavoletta:** "Dettagliata" o "Semplice". **Scritte:** "Braille e testo in nero" (già scelto), "Braille"
   o "Solo testo in nero". Il testo in nero sono le lettere normali, qui in rilievo.
   **Lingua della tavoletta:** quella del Braille, della legenda e della descrizione.
4. **La zona della mappa**, in uno dei due modi:
   - con il mouse: sposta il quadrato sulla mappa;
   - con la tastiera: scrivi "Dove sono io", latitudine e longitudine come le copia
     Google Maps. La pagina risponde "Trovato.", "Sei vicino al bordo.", o che quel posto è fuori
     dalla mappa. Per provare con il Navile: `44.53307, 11.3491`. Oppure scrivi i millimetri sul foglio:
     "Altre opzioni", "Posizione sulla pagina (mm)", Sinistra e Alto.

   Negli esempi la scala e il "Centro della mappa" ci sono già: sono nel nome del PDF.
   Fai così anche con le tue mappe: aggiungi al nome la scala, con il trattino al posto
   dei due punti, e la coordinata del centro del foglio come la copia Google Maps. Per
   esempio `Navile 1-5000 44.53571, 11.34964.pdf` è la mappa del Navile in scala 1:5000.
   **Cono:** sulla tavoletta ce n'è uno, al centro. Se lo vuoi in un altro punto scegli "Dove scelgo io",
   poi fai clic sulla mappa. Il QR code accanto al nord apre quel posto sul telefono.
5. Premi "Costruisci": è in fondo, sempre in vista anche con le altre opzioni aperte. Con lo screen reader lo trovi
   anche dal suo titolo, "Costruisci la tavoletta". Se c'è qualcosa da correggere, la pagina ti porta in quel campo e
   dice che cosa scrivere.
   Ci vogliono da uno a cinque minuti, secondo il computer e la grandezza della tavoletta. Scegli una zona, non tutta la
   mappa: una mappa intera può richiedere anche mezz'ora, e i dettagli sarebbero troppo piccoli per le dita.
   Ogni mezzo minuto la pagina dice a che punto è ("Passo 5 di 9…"). Se cambi idea, cambia quello che vuoi e premi di nuovo
   "Costruisci", oppure premi "Ferma". Quando è pronta, la pagina dice "Fatta." e al posto della mappa si vede la
   tavoletta. Se non riesce, dice perché e che cosa fare.
6. Premi "Salva i file" e scegli una cartella. Dentro ci sono:
   - `model.stl`: la tavoletta da stampare. Se è più grande del piatto della stampante,
     esce in pezzi che ci stanno, `model_A1.stl`, `model_A2.stl`… (righe A, B… dall'alto,
     colonne 1, 2… da sinistra; sotto ogni pezzo c'è il suo nome). Quanto è grande il piatto si scrive in
     "Altre opzioni", "Piatto di stampa": ci sono già 256 × 256 mm; per la A1 mini scrivi 180 × 180. Il programma se lo ricorda.
     I pezzi si incastrano con linguette a coda di rondine: appoggia il pezzo in basso a destra
     e cala gli altri dall'alto, andando verso sinistra e verso l'alto.
     Se non entrano, o se ballano, cambia "Tolleranza degli incastri" nella prima pagina: 0,1 mm è stretto,
     0,15 o 0,2 entra facile. Il programma si ricorda anche questa;
   - `parts`: la stessa tavoletta, un file per strato, per darle più colori;
   - `legend.stl`: la legenda tattile;
   - `description.txt`: il testo per chi legge la tavoletta;
   - `ritaglio.png`: la parte della mappa scelta, con i tagli dei pezzi.

## 3. Cambiare altezze e texture

"Regola" apre un'altra finestra. In cima ci sono "Ugello" e "Strato": scrivi quelli della
tua stampante (di partenza 0,4 e 0,12 mm). Per ogni strato (edifici, prato, acqua…) puoi cambiare
l'altezza e la texture, scegliendo fra tutte: in cima all'elenco ci sono quelle consigliate. Per gli oggetti
(albero, fontana, statua) scegli la forma: punto stondato (una cupola), punto piatto (un cilindro), anello,
croce, pentagono, quadrato, triangolo. Sotto ci sono anche il motivo, il bordo e la misura; in "Altro"
"Unisci a…", che fa di due strati uno solo. Premi "Aggiorna", poi torna alla prima pagina e premi "Salva i file".

"Tutte le regolazioni" (in fondo a "Regola", e in "Altre opzioni" della prima pagina) apre una
finestra con le regolazioni del programma: "Base" mostra le più usate, "Avanzate" tutte. Cerca con una parola,
cambia quello che vuoi e premi "Ricostruisci". Le regolazioni cambiate sono segnate, e
ognuna si riporta al valore di partenza con un pulsante. Valgono solo per quella mappa.

Che cosa fa una scelta si legge passandoci sopra con il mouse, o arrivandoci con il tasto Tab. Con "Mostra le
spiegazioni", in cima a ogni pagina, sta scritto sotto ogni scelta.

"Lingua dell'interfaccia", in cima a ogni pagina, cambia le scritte di tutte le pagine aperte:
"Italiano" o "English". Non cambia la lingua della tavoletta: quella è "Lingua della tavoletta", nella prima pagina.
Il programma si ricorda la lingua scelta e se vuoi le spiegazioni.

## 4. Stampare la tavoletta e la legenda

La tavoletta è fatta per l'ugello e lo strato scritti in "Regola" (di partenza 0,4 e
0,12 mm). In Bambu Studio usa gli stessi, e poche altre regolazioni:

- ugello da 0,4 mm e strati da 0,12 mm (altezza dello strato, "layer height"): con strati
  sottili le cupole e il Braille sono lisci, senza punte;
- PLA;
- la tavoletta in piano, con la base sul piatto;
- pareti esterne lente, 40-50 mm/s ("outer wall");
- ventola al massimo;
- 4 o 5 strati pieni sopra ("top shell layers").

Con un colore solo apri `model.stl` (o i pezzi, uno alla volta). Con più colori importa
insieme tutti i file della cartella `parts` (per una tavoletta in pezzi, quelli di una
cartella, per esempio `parts/A1`) e rispondi "Sì" quando chiede se caricarli come un oggetto
solo con più parti. La tavoletta di partenza è di 170 × 170 mm: sta sul piatto della A1 mini (180 × 180).

**La legenda** è `legend.stl`: stampala con le stesse regolazioni e dalla a chi legge
insieme alla tavoletta. Ha un esempio di ogni cosa che c'è sulla tavoletta, e solo di
quelle.

Altri consigli sulla stampa del Braille (in inglese):
https://braille3d.com/beginners-guide-to-3d-printing-braille-at-home/

## 5. Che cosa annotare

Con parole tue:

- dove ti sei fermato o che cosa non hai capito, con il messaggio che hai visto o sentito;
- se usi uno screen reader, quale (NVDA, JAWS, Assistente vocale…) e che cosa non leggeva;
- sulla tavoletta stampata: che cosa si riconosce al tatto, che cosa no, che cosa si
  confonde;
- la versione del programma: è scritta in fondo ad "Altre opzioni".

Mandalo come preferisci:

- a chi ti ha dato il programma, per email o a voce;
- su GitHub, se hai un account: https://github.com/PiGrego/pdf-map-to-stl/issues, "New issue".

## Licenza

Titolare: Gregorio Pisaneschi, membro della start-up BrailleFly e socio Corifea. BrailleFly ha
contribuito con le stampe, Corifea con i pareri dei lettori ciechi, ed entrambe con l'evento pubblico
del 13 dicembre 2026.

Il programma è libero ([GNU AGPL, versione 3 o successive](LICENSE)): si può usare, cambiare e passare
ad altri, anche a pagamento. Chi ne passa una versione cambiata, o la fa usare in rete, dà anche il suo
codice con la stessa licenza. Nessuna garanzia. Le mappe restano di chi le ha disegnate.
