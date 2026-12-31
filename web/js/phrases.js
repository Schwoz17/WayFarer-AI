import { NG_LABELS, NG_SIDES, NG_WHERE, NG_PHRASES, NG_DRAFT } from "./phrases_ng.js";
import { NAV } from "./nav_phrases.js";
import { EXTRA, POSE_KEYS } from "./phrases_extra.js";
// Spoken phrases for the phone-only app. Unknown languages fall back to English.
// Alert labels and sides mirror server/alerts.py.

export const LABELS = {
  en: { person: "Person", car: "Car", bus: "Bus", truck: "Truck", motorcycle: "Motorbike", bicycle: "Bicycle",
    train: "Train", dog: "Dog", horse: "Horse", cow: "Cow", cat: "Cat", chair: "Chair", bench: "Bench",
    "dining table": "Table", "potted plant": "Plant", "fire hydrant": "Hydrant", suitcase: "Suitcase",
    couch: "Sofa", obstacle: "Obstacle", head: "Head-level obstacle", stairs: "Stairs", _: "Obstacle" },
  fr: { person: "Personne", car: "Voiture", bus: "Bus", truck: "Camion", motorcycle: "Moto", bicycle: "Vélo",
    dog: "Chien", chair: "Chaise", bench: "Banc", "dining table": "Table", obstacle: "Obstacle",
    head: "Obstacle à hauteur de tête", stairs: "Escalier", _: "Obstacle" },
  es: { person: "Persona", car: "Coche", bus: "Autobús", truck: "Camión", motorcycle: "Moto", bicycle: "Bicicleta",
    dog: "Perro", chair: "Silla", obstacle: "Obstáculo", head: "Obstáculo a la altura de la cabeza",
    stairs: "Escaleras", _: "Obstáculo" },
  pt: { person: "Pessoa", car: "Carro", bus: "Ônibus", truck: "Caminhão", motorcycle: "Moto", bicycle: "Bicicleta",
    dog: "Cão", chair: "Cadeira", obstacle: "Obstáculo", head: "Obstáculo na altura da cabeça", stairs: "Escada",
    _: "Obstáculo" },
  de: { person: "Person", car: "Auto", bus: "Bus", truck: "Lastwagen", motorcycle: "Motorrad", bicycle: "Fahrrad",
    dog: "Hund", chair: "Stuhl", obstacle: "Hindernis", head: "Hindernis auf Kopfhöhe", stairs: "Treppe",
    _: "Hindernis" },
  ar: { person: "شخص", car: "سيارة", bus: "حافلة", truck: "شاحنة", motorcycle: "دراجة نارية", bicycle: "دراجة",
    dog: "كلب", chair: "كرسي", obstacle: "عائق", head: "عائق بمستوى الرأس", stairs: "درج", _: "عائق" },
};

export const SIDES = {
  en: { left: "left", right: "right", centre: "ahead", approaching: "approaching" },
  fr: { left: "à gauche", right: "à droite", centre: "devant", approaching: "approche" },
  es: { left: "a la izquierda", right: "a la derecha", centre: "delante", approaching: "se acerca" },
  pt: { left: "à esquerda", right: "à direita", centre: "à frente", approaching: "aproximando" },
  de: { left: "links", right: "rechts", centre: "vorne", approaching: "kommt näher" },
  ar: { left: "يسار", right: "يمين", centre: "أمامك", approaching: "يقترب" },
};

export const PHRASES = {
  en: {
    start: "WayFarer is starting. It adds to your cane. It does not replace it.",
    ready: "WayFarer is ready. Walk slowly. Tap the screen to hear what is ahead.",
    loading: "Loading the vision models. Please wait.",
    guide_lost: "Guide lost, please stop.",
    guide_back: "Guide is back.",
    no_camera: "I can't use the camera. Please allow camera access, then start again.",
    no_detector: "Hazard detection could not start. Use your cane with extra care.",
    no_depth: "Head-level detection is off on this phone. Use your cane with extra care.",
    describe_none: "I don't see anything close in front of you.",
    describe_list: "I can see {items}.",
    and: "and",
    nothing_to_repeat: "I haven't said anything yet.",
  },
  fr: {
    start: "WayFarer démarre. Il complète votre canne, il ne la remplace pas.",
    ready: "WayFarer est prêt. Marchez lentement. Touchez l'écran pour savoir ce qu'il y a devant.",
    loading: "Chargement des modèles de vision. Veuillez patienter.",
    guide_lost: "Guide perdu, arrêtez-vous.",
    guide_back: "Le guide est de retour.",
    no_camera: "Je ne peux pas utiliser la caméra. Autorisez l'accès à la caméra, puis recommencez.",
    no_detector: "La détection des obstacles n'a pas pu démarrer. Utilisez votre canne avec une grande prudence.",
    no_depth: "La détection à hauteur de tête est désactivée sur ce téléphone. Utilisez votre canne avec prudence.",
    describe_none: "Je ne vois rien de proche devant vous.",
    describe_list: "Je vois {items}.",
    and: "et",
    nothing_to_repeat: "Je n'ai encore rien dit.",
  },
  es: {
    start: "WayFarer se está iniciando. Complementa su bastón, no lo reemplaza.",
    ready: "WayFarer está listo. Camine despacio. Toque la pantalla para saber qué hay delante.",
    loading: "Cargando los modelos de visión. Espere, por favor.",
    guide_lost: "Guía perdida, deténgase.",
    guide_back: "La guía ha vuelto.",
    no_camera: "No puedo usar la cámara. Permita el acceso a la cámara y vuelva a empezar.",
    no_detector: "La detección de obstáculos no pudo iniciarse. Use su bastón con mucho cuidado.",
    no_depth: "La detección a la altura de la cabeza está desactivada en este teléfono. Use su bastón con cuidado.",
    describe_none: "No veo nada cerca delante de usted.",
    describe_list: "Veo {items}.",
    and: "y",
    nothing_to_repeat: "Todavía no he dicho nada.",
  },
  pt: {
    start: "O WayFarer está a iniciar. Complementa a sua bengala, não a substitui.",
    ready: "O WayFarer está pronto. Caminhe devagar. Toque no ecrã para saber o que está à frente.",
    loading: "A carregar os modelos de visão. Aguarde.",
    guide_lost: "Guia perdido, pare.",
    guide_back: "O guia voltou.",
    no_camera: "Não consigo usar a câmara. Permita o acesso à câmara e comece de novo.",
    no_detector: "A deteção de obstáculos não arrancou. Use a bengala com muito cuidado.",
    no_depth: "A deteção à altura da cabeça está desligada neste telemóvel. Use a bengala com cuidado.",
    describe_none: "Não vejo nada perto à sua frente.",
    describe_list: "Vejo {items}.",
    and: "e",
    nothing_to_repeat: "Ainda não disse nada.",
  },
  de: {
    start: "WayFarer startet. Es ergänzt Ihren Stock, es ersetzt ihn nicht.",
    ready: "WayFarer ist bereit. Gehen Sie langsam. Tippen Sie auf den Bildschirm, um zu hören, was vor Ihnen ist.",
    loading: "Die Bildmodelle werden geladen. Bitte warten.",
    guide_lost: "Führung verloren, bitte stehen bleiben.",
    guide_back: "Die Führung ist zurück.",
    no_camera: "Ich kann die Kamera nicht benutzen. Bitte erlauben Sie den Kamerazugriff und starten Sie neu.",
    no_detector: "Die Hinderniserkennung konnte nicht starten. Benutzen Sie Ihren Stock besonders vorsichtig.",
    no_depth: "Die Erkennung auf Kopfhöhe ist auf diesem Telefon aus. Benutzen Sie Ihren Stock vorsichtig.",
    describe_none: "Ich sehe nichts in Ihrer Nähe vor Ihnen.",
    describe_list: "Ich sehe {items}.",
    and: "und",
    nothing_to_repeat: "Ich habe noch nichts gesagt.",
  },
  ar: {
    start: "يبدأ ويفارر الآن. إنه يساعد عصاك ولا يحل محلها.",
    ready: "ويفارر جاهز. امشِ ببطء. المس الشاشة لتعرف ما أمامك.",
    loading: "جارٍ تحميل نماذج الرؤية. يرجى الانتظار.",
    guide_lost: "فُقد الدليل، توقف من فضلك.",
    guide_back: "عاد الدليل.",
    no_camera: "لا أستطيع استخدام الكاميرا. اسمح بالوصول إلى الكاميرا ثم ابدأ من جديد.",
    no_detector: "تعذر تشغيل كشف العوائق. استخدم عصاك بحذر شديد.",
    no_depth: "كشف العوائق بمستوى الرأس متوقف على هذا الهاتف. استخدم عصاك بحذر.",
    describe_none: "لا أرى شيئًا قريبًا أمامك.",
    describe_list: "أرى {items}.",
    and: "و",
    nothing_to_repeat: "لم أقل شيئًا بعد.",
  },
};

export const LANGS = { en: "English", fr: "Français", es: "Español", pt: "Português", de: "Deutsch", ar: "العربية",
  yo: "Yorùbá (beta)", ha: "Hausa (beta)", ig: "Igbo (beta)" };
// Languages spoken only by WayFarer's own voices (phones have no system voice for them).
export const OWN_VOICE_LANGS = new Set(["yo", "ha", "ig"]);
export { NG_DRAFT };

export function t(key, lang = "en", vars = {}) {
  const table = PHRASES[lang] || PHRASES.en;
  let s = table[key] ?? PHRASES.en[key] ?? key;
  for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, v);
  return s;
}

// "a chair ahead, a person on your left" from summarise() output (top 3 items).
export function describe(items, lang = "en") {
  if (!items.length) return t("describe_none", lang);
  const labels = LABELS[lang] || LABELS.en, sides = SIDES[lang] || SIDES.en;
  const parts = items.slice(0, 3).map((it) => {
    const name = (labels[it.cls] || LABELS.en[it.cls] || it.cls).toLowerCase();
    return `${name} ${sides[it.side] || sides.centre}`;
  });
  const list = parts.length > 1 ? parts.slice(0, -1).join(", ") + ` ${t("and", lang)} ` + parts[parts.length - 1] : parts[0];
  return t("describe_list", lang, { items: list });
}

// ---------------- naming vocabulary (vocab.js keys) ----------------
const NAMES = {
  en: { exit_sign: "Exit sign", dustbin: "Dustbin", pole: "Pole", pillar: "Pillar", tree: "Tree", wall: "Wall", door: "Door", glass_door: "Glass door",
    lift: "Lift", fence: "Fence", barrier: "Barrier", boxes: "Boxes", bucket: "Bucket", generator: "Generator", stall: "Stall",
    bush: "Bush", signboard: "Signboard", table: "Table", stairs_up: "Stairs going up", stairs_down: "Stairs going down",
    escalator: "Escalator", ramp: "Ramp", gutter: "Open gutter", pothole: "Pothole", kerb: "Kerb", puddle: "Puddle" },
  fr: { exit_sign: "Panneau de sortie", dustbin: "Poubelle", pole: "Poteau", pillar: "Pilier", tree: "Arbre", wall: "Mur", door: "Porte", glass_door: "Porte vitrée",
    lift: "Ascenseur", fence: "Clôture", barrier: "Barrière", boxes: "Cartons", bucket: "Seau", generator: "Groupe électrogène",
    stall: "Étal", bush: "Buisson", signboard: "Panneau", table: "Table", stairs_up: "Escalier qui monte",
    stairs_down: "Escalier qui descend", escalator: "Escalator", ramp: "Rampe", gutter: "Caniveau ouvert", pothole: "Nid-de-poule",
    kerb: "Bordure", puddle: "Flaque" },
  es: { exit_sign: "Señal de salida", dustbin: "Papelera", pole: "Poste", pillar: "Pilar", tree: "Árbol", wall: "Pared", door: "Puerta", glass_door: "Puerta de cristal",
    lift: "Ascensor", fence: "Valla", barrier: "Barrera", boxes: "Cajas", bucket: "Cubo", generator: "Generador", stall: "Puesto",
    bush: "Arbusto", signboard: "Letrero", table: "Mesa", stairs_up: "Escaleras que suben", stairs_down: "Escaleras que bajan",
    escalator: "Escalera mecánica", ramp: "Rampa", gutter: "Cuneta abierta", pothole: "Bache", kerb: "Bordillo", puddle: "Charco" },
  pt: { exit_sign: "Sinal de saída", dustbin: "Caixote do lixo", pole: "Poste", pillar: "Pilar", tree: "Árvore", wall: "Parede", door: "Porta", glass_door: "Porta de vidro",
    lift: "Elevador", fence: "Cerca", barrier: "Barreira", boxes: "Caixas", bucket: "Balde", generator: "Gerador", stall: "Banca",
    bush: "Arbusto", signboard: "Placa", table: "Mesa", stairs_up: "Escada a subir", stairs_down: "Escada a descer",
    escalator: "Escada rolante", ramp: "Rampa", gutter: "Valeta aberta", pothole: "Buraco", kerb: "Lancil", puddle: "Poça" },
  de: { exit_sign: "Ausgangsschild", dustbin: "Mülleimer", pole: "Pfosten", pillar: "Säule", tree: "Baum", wall: "Wand", door: "Tür", glass_door: "Glastür",
    lift: "Aufzug", fence: "Zaun", barrier: "Absperrung", boxes: "Kartons", bucket: "Eimer", generator: "Generator", stall: "Verkaufsstand",
    bush: "Busch", signboard: "Schild", table: "Tisch", stairs_up: "Treppe nach oben", stairs_down: "Treppe nach unten",
    escalator: "Rolltreppe", ramp: "Rampe", gutter: "Offene Rinne", pothole: "Schlagloch", kerb: "Bordstein", puddle: "Pfütze" },
  ar: { exit_sign: "لافتة مخرج", dustbin: "سلة مهملات", pole: "عمود", pillar: "عمود خرساني", tree: "شجرة", wall: "جدار", door: "باب", glass_door: "باب زجاجي",
    lift: "مصعد", fence: "سياج", barrier: "حاجز", boxes: "صناديق", bucket: "دلو", generator: "مولد كهرباء", stall: "كشك",
    bush: "شجيرة", signboard: "لافتة", table: "طاولة", stairs_up: "درج صاعد", stairs_down: "درج نازل",
    escalator: "سلم متحرك", ramp: "منحدر", gutter: "مجرى مفتوح", pothole: "حفرة", kerb: "حافة الرصيف", puddle: "بركة ماء" },
};
for (const [lang, names] of Object.entries(NAMES)) Object.assign(LABELS[lang], names);

export const WHERE = {
  en: { left: "on your left", right: "on your right", centre: "ahead" },
  fr: { left: "sur votre gauche", right: "sur votre droite", centre: "devant vous" },
  es: { left: "a su izquierda", right: "a su derecha", centre: "delante" },
  pt: { left: "à sua esquerda", right: "à sua direita", centre: "à frente" },
  de: { left: "links von Ihnen", right: "rechts von Ihnen", centre: "vor Ihnen" },
  ar: { left: "على يسارك", right: "على يمينك", centre: "أمامك" },
};

// ---------------- stairs and drop-offs ----------------
const STAIR_PHRASES = {
  en: {
    drop_ahead: "Stop. The ground drops right in front of you. Check with your cane.",
    drop_gutter: "Stop. Open gutter right in front of you.",
    drop_kerb: "Stop. Kerb right in front of you. Check with your cane.",
    drop_pothole: "Stop. Hole in the ground right in front of you.",
    stairs_unsure: "Stairs ahead. I'm not sure if they go up or down. Please stop and check with your cane.",
    stairs_up_seen: "Stairs going up, {where}. Walk slowly.",
    stairs_down_seen: "Careful. Stairs going down, {where}. Walk slowly.",
    stairs_escalator_seen: "Escalator, {where}. Walk slowly.",
    stairs_turn: "The stairs are a little to your {side}. Turn slightly {side}.",
    stairs_lost: "I can't see the stairs any more. Please stop and turn slowly.",
    stairs_up_edge: "Stop. The first step is just ahead. Find it with your cane and hold the handrail. Then go up.",
    stairs_down_edge: "Stop. The stairs go down right in front of you. Find the edge with your cane and hold the handrail.",
    stairs_escalator_edge: "Stop. The escalator is just ahead. Hold the handrail and step on carefully.",
    stairs_up_on: "Going up. Keep holding the handrail.",
    stairs_down_on: "Going down. Keep holding the handrail.",
    stairs_escalator_on: "On the escalator. Hold the handrail.",
    stairs_end: "The stairs seem to end here. Check with your cane before walking on.",
  },
  fr: {
    drop_ahead: "Arrêtez-vous. Le sol descend juste devant vous. Vérifiez avec votre canne.",
    drop_gutter: "Arrêtez-vous. Caniveau ouvert juste devant vous.",
    drop_kerb: "Arrêtez-vous. Bordure juste devant vous. Vérifiez avec votre canne.",
    drop_pothole: "Arrêtez-vous. Trou dans le sol juste devant vous.",
    stairs_unsure: "Escalier devant. Je ne sais pas s'il monte ou descend. Arrêtez-vous et vérifiez avec votre canne.",
    stairs_up_seen: "Escalier qui monte, {where}. Marchez lentement.",
    stairs_down_seen: "Attention. Escalier qui descend, {where}. Marchez lentement.",
    stairs_escalator_seen: "Escalator, {where}. Marchez lentement.",
    stairs_turn: "L'escalier est un peu {side}. Tournez légèrement {side}.",
    stairs_lost: "Je ne vois plus l'escalier. Arrêtez-vous et tournez lentement.",
    stairs_up_edge: "Arrêtez-vous. La première marche est juste devant. Trouvez-la avec votre canne et tenez la rampe. Puis montez.",
    stairs_down_edge: "Arrêtez-vous. L'escalier descend juste devant vous. Trouvez le bord avec votre canne et tenez la rampe.",
    stairs_escalator_edge: "Arrêtez-vous. L'escalator est juste devant. Tenez la rampe et montez prudemment.",
    stairs_up_on: "Vous montez. Gardez la main sur la rampe.",
    stairs_down_on: "Vous descendez. Gardez la main sur la rampe.",
    stairs_escalator_on: "Sur l'escalator. Tenez la rampe.",
    stairs_end: "L'escalier semble finir ici. Vérifiez avec votre canne avant d'avancer.",
  },
  es: {
    drop_ahead: "Deténgase. El suelo baja justo delante de usted. Compruébelo con su bastón.",
    drop_gutter: "Deténgase. Cuneta abierta justo delante.",
    drop_kerb: "Deténgase. Bordillo justo delante. Compruébelo con su bastón.",
    drop_pothole: "Deténgase. Agujero en el suelo justo delante.",
    stairs_unsure: "Escaleras delante. No sé si suben o bajan. Deténgase y compruébelo con su bastón.",
    stairs_up_seen: "Escaleras que suben, {where}. Camine despacio.",
    stairs_down_seen: "Cuidado. Escaleras que bajan, {where}. Camine despacio.",
    stairs_escalator_seen: "Escalera mecánica, {where}. Camine despacio.",
    stairs_turn: "Las escaleras están un poco {side}. Gire ligeramente {side}.",
    stairs_lost: "Ya no veo las escaleras. Deténgase y gire despacio.",
    stairs_up_edge: "Deténgase. El primer escalón está justo delante. Búsquelo con el bastón y agárrese al pasamanos. Luego suba.",
    stairs_down_edge: "Deténgase. Las escaleras bajan justo delante. Busque el borde con el bastón y agárrese al pasamanos.",
    stairs_escalator_edge: "Deténgase. La escalera mecánica está justo delante. Agárrese al pasamanos y suba con cuidado.",
    stairs_up_on: "Subiendo. Siga agarrado al pasamanos.",
    stairs_down_on: "Bajando. Siga agarrado al pasamanos.",
    stairs_escalator_on: "En la escalera mecánica. Agárrese al pasamanos.",
    stairs_end: "Las escaleras parecen terminar aquí. Compruébelo con el bastón antes de seguir.",
  },
  pt: {
    drop_ahead: "Pare. O chão desce mesmo à sua frente. Verifique com a bengala.",
    drop_gutter: "Pare. Valeta aberta mesmo à sua frente.",
    drop_kerb: "Pare. Lancil mesmo à sua frente. Verifique com a bengala.",
    drop_pothole: "Pare. Buraco no chão mesmo à sua frente.",
    stairs_unsure: "Escada à frente. Não sei se sobe ou desce. Pare e verifique com a bengala.",
    stairs_up_seen: "Escada a subir, {where}. Caminhe devagar.",
    stairs_down_seen: "Cuidado. Escada a descer, {where}. Caminhe devagar.",
    stairs_escalator_seen: "Escada rolante, {where}. Caminhe devagar.",
    stairs_turn: "A escada está um pouco {side}. Vire ligeiramente {side}.",
    stairs_lost: "Já não vejo a escada. Pare e vire devagar.",
    stairs_up_edge: "Pare. O primeiro degrau está mesmo à frente. Encontre-o com a bengala e segure o corrimão. Depois suba.",
    stairs_down_edge: "Pare. A escada desce mesmo à sua frente. Encontre a beira com a bengala e segure o corrimão.",
    stairs_escalator_edge: "Pare. A escada rolante está mesmo à frente. Segure o corrimão e entre com cuidado.",
    stairs_up_on: "A subir. Continue a segurar o corrimão.",
    stairs_down_on: "A descer. Continue a segurar o corrimão.",
    stairs_escalator_on: "Na escada rolante. Segure o corrimão.",
    stairs_end: "A escada parece acabar aqui. Verifique com a bengala antes de continuar.",
  },
  de: {
    drop_ahead: "Stopp. Direkt vor Ihnen geht es nach unten. Prüfen Sie mit dem Stock.",
    drop_gutter: "Stopp. Offene Rinne direkt vor Ihnen.",
    drop_kerb: "Stopp. Bordstein direkt vor Ihnen. Prüfen Sie mit dem Stock.",
    drop_pothole: "Stopp. Loch im Boden direkt vor Ihnen.",
    stairs_unsure: "Treppe voraus. Ich weiß nicht, ob sie nach oben oder unten führt. Bitte bleiben Sie stehen und prüfen Sie mit dem Stock.",
    stairs_up_seen: "Treppe nach oben, {where}. Gehen Sie langsam.",
    stairs_down_seen: "Vorsicht. Treppe nach unten, {where}. Gehen Sie langsam.",
    stairs_escalator_seen: "Rolltreppe, {where}. Gehen Sie langsam.",
    stairs_turn: "Die Treppe ist etwas {side}. Drehen Sie sich leicht nach {side}.",
    stairs_lost: "Ich sehe die Treppe nicht mehr. Bitte bleiben Sie stehen und drehen Sie sich langsam.",
    stairs_up_edge: "Stopp. Die erste Stufe ist direkt vor Ihnen. Ertasten Sie sie mit dem Stock und halten Sie sich am Geländer fest. Dann nach oben.",
    stairs_down_edge: "Stopp. Die Treppe führt direkt vor Ihnen nach unten. Ertasten Sie die Kante mit dem Stock und halten Sie sich am Geländer fest.",
    stairs_escalator_edge: "Stopp. Die Rolltreppe ist direkt vor Ihnen. Halten Sie sich am Handlauf fest und steigen Sie vorsichtig auf.",
    stairs_up_on: "Es geht nach oben. Halten Sie sich weiter am Geländer fest.",
    stairs_down_on: "Es geht nach unten. Halten Sie sich weiter am Geländer fest.",
    stairs_escalator_on: "Auf der Rolltreppe. Halten Sie sich am Handlauf fest.",
    stairs_end: "Die Treppe scheint hier zu enden. Prüfen Sie mit dem Stock, bevor Sie weitergehen.",
  },
  ar: {
    drop_ahead: "توقف. الأرض تنخفض أمامك مباشرة. تحقق بعصاك.",
    drop_gutter: "توقف. مجرى مفتوح أمامك مباشرة.",
    drop_kerb: "توقف. حافة رصيف أمامك مباشرة. تحقق بعصاك.",
    drop_pothole: "توقف. حفرة في الأرض أمامك مباشرة.",
    stairs_unsure: "درج أمامك. لست متأكدًا هل هو صاعد أم نازل. توقف من فضلك وتحقق بعصاك.",
    stairs_up_seen: "درج صاعد، {where}. امشِ ببطء.",
    stairs_down_seen: "انتبه. درج نازل، {where}. امشِ ببطء.",
    stairs_escalator_seen: "سلم متحرك، {where}. امشِ ببطء.",
    stairs_turn: "الدرج قليلًا إلى {side}. استدر قليلًا إلى {side}.",
    stairs_lost: "لم أعد أرى الدرج. توقف من فضلك واستدر ببطء.",
    stairs_up_edge: "توقف. الدرجة الأولى أمامك مباشرة. تحسسها بعصاك وامسك الدرابزين. ثم اصعد.",
    stairs_down_edge: "توقف. الدرج ينزل أمامك مباشرة. تحسس الحافة بعصاك وامسك الدرابزين.",
    stairs_escalator_edge: "توقف. السلم المتحرك أمامك مباشرة. امسك الدرابزين واصعد بحذر.",
    stairs_up_on: "أنت تصعد. واصل الإمساك بالدرابزين.",
    stairs_down_on: "أنت تنزل. واصل الإمساك بالدرابزين.",
    stairs_escalator_on: "على السلم المتحرك. امسك الدرابزين.",
    stairs_end: "يبدو أن الدرج ينتهي هنا. تحقق بعصاك قبل أن تتابع.",
  },
};
for (const [lang, table] of Object.entries(STAIR_PHRASES)) Object.assign(PHRASES[lang], table);

// Fill {where} and {side} for stair guidance.
export function stairText(out, lang = "en") {
  const where = (WHERE[lang] || WHERE.en)[out.vars?.side || "centre"];
  const sides = SIDES[lang] || SIDES.en;
  const sideWord = out.vars?.side && out.vars.side !== "centre" ? sides[out.vars.side] : "";
  // "à gauche" / "a la izquierda" already carry the preposition; English uses bare left/right.
  return t(out.key, lang, { where, side: sideWord }).replaceAll("{side}", sideWord);
}

// Nigerian languages (draft, see phrases_ng.js).
for (const lang of Object.keys(NG_PHRASES)) {
  LABELS[lang] = { ...NG_LABELS[lang] };
  SIDES[lang] = NG_SIDES[lang];
  WHERE[lang] = NG_WHERE[lang];
  PHRASES[lang] = { ...NG_PHRASES[lang] };
}

// Keys every language must have (safety and core). Navigation phrases are merged after this:
// complete in English and French, safety-critical ones in every language, the rest fall back to English.
export const CORE_KEYS = Object.keys(PHRASES.en);
for (const [lang, table] of Object.entries(NAV)) PHRASES[lang] = { ...table, ...(PHRASES[lang] || {}) };
for (const [lang, table] of Object.entries(EXTRA)) PHRASES[lang] = { ...table, ...(PHRASES[lang] || {}) };
export { POSE_KEYS };
export const NAV_SAFETY_KEYS = [...POSE_KEYS, "nav_start_room", "arrived_room", "door_wrong_way", "unsure", "keep_going", "keep_looking", "stopped"];

// Name of a "find" target in a language: "a door" style words are kept simple: "door", "exit".
export function findTargetName(target, lang = "en") {
  const labels = LABELS[lang] || LABELS.en;
  const key = { exit: null, stairs: "stairs", lift: "lift", door: "door", chair: "chair", table: "table", dustbin: "dustbin", person: "person", bench: "bench" }[target];
  if (target === "exit") return (PHRASES[lang]?.place_exit || PHRASES.en.place_exit);
  return (labels[key] || LABELS.en[key] || target).toLowerCase();
}
export function findText(out, target, lang = "en") {
  const name = findTargetName(target, lang), where = (WHERE[lang] || WHERE.en)[out.vars?.side || "centre"];
  const dir = out.vars?.arrow ? t(`dir_${out.vars.arrow}`, lang) : where;
  return t(out.key, lang, { target: name, Target: name[0].toUpperCase() + name.slice(1), where, dir, text: out.vars?.text || "" });
}
