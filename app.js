"use strict";

/* =========================
   CONFIGURACIÓN
========================= */

const DAYS = [
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo"
];


/* =========================
   ESTADO
========================= */

let accounts =
    readJSON("studyAccounts",[]);

let currentAccount =
    localStorage.getItem(
        "studyCurrentAccount"
    ) || null;

// La identidad activa siempre se confirma con el servidor, no con el caché local.
let verifiedAccountId = null;

async function authRequest(endpoint, method = "GET", body, keepalive = false, timeout = 15000){
    if(location.protocol === "file:"){
        throw new Error("Abre Study Hub desde la terminal con study_hub.py.");
    }
    const multipart = body instanceof FormData;
    let response;
    try{
        response = await fetch(`/api/auth/${endpoint}`, {
            method,
            credentials:"same-origin",
            headers:method === "GET" || multipart ? {} : {"Content-Type":"application/json"},
            body:method === "GET" ? undefined : multipart ? body : JSON.stringify(body || {}),
            keepalive,
            signal:AbortSignal.timeout(timeout)
        });
    }catch(error){
        if(error.name === "TimeoutError") throw new Error("La solicitud tardó demasiado. Puedes intentarlo de nuevo.");
        throw new Error("No se pudo conectar con Study Hub. Comprueba que esté encendido.");
    }
    const data = await response.json().catch(() => null);
    if(!response.ok || data === null){
        const error = new Error(data?.error || "Abre Study Hub desde la terminal con study_hub.py.");
        error.status = response.status;
        throw error;
    }
    return data;
}

function rememberServerAccount(account){
    // El navegador conserva solamente datos públicos del perfil.
    const index = accounts.findIndex(item => String(item.id) === String(account.id));
    if(index < 0) accounts.push(account);
    else Object.assign(accounts[index], account);
    writeJSON("studyAccounts", accounts);
    return account;
}

async function restoreServerSession(){
    currentAccount = null;
    localStorage.removeItem("studyCurrentAccount");
    if(location.protocol === "file:") return;
    try{
        const {account} = await authRequest("me");
        rememberServerAccount(account);
        currentAccount = String(account.id);
        verifiedAccountId = currentAccount;
        localStorage.setItem("studyCurrentAccount", currentAccount);
    }catch(error){
        if(error.status !== 401) showAccountServiceStatus(error.message);
    }
}

let currentPage = "home";

let historyPages = ["home"];

let historyIndex = 0;

let currentFilter = "all";

let tasks = [];
const taskRequests = new Set();
let draftTaskId = null;

let chartWeekOffset = 0;
let recordedStudy = {byDay:{}, totalMs:0};
let trackingAccount = null;
let activeSince = null;
let lastStudyInput = null;
const STUDY_IDLE_MS = 60_000;

let boardData = "";

let canvas = null;

let ctx = null;

let drawing = false;

let tool = "pen";

let undoStack = [];

let redoStack = [];


/* =========================
   USUARIOS / CLASES
========================= */

let studyUsers =
    readJSON(
        "studyUsers",
        []
    );

let studyClasses =
    readJSON(
        "studyClasses",
        []
    );

/* =========================
   LOCAL STORAGE
========================= */

function readJSON(key,fallback){

    try{

        const raw =
            localStorage.getItem(key);

        return raw
            ? JSON.parse(raw)
            : fallback;

    }catch(error){

        return fallback;

    }

}


function writeJSON(key,value){

    localStorage.setItem(
        key,
        JSON.stringify(value)
    );

}


function accountKey(suffix){

    if(currentAccount){

        return (
            "study_" +
            currentAccount +
            "_" +
            suffix
        );

    }

    return "study_guest_" + suffix;

}


/* =========================
   COPIAS DE SEGURIDAD
========================= */

const BACKUP_FORMAT = "study-hub-backup";
const BACKUP_VERSION = 1;


function isStudyHubStorageKey(key){

    return (
        /^(studyAccounts|studyCurrentAccount|studyUsers|studyClasses)$/.test(key) ||
        /^study_(guest|[\w-]+)_(tasks|hours|activity|board)$/.test(key)
    );

}


function getStudyHubStorageEntries(){

    const entries = [];

    for(let index = 0; index < localStorage.length; index++){

        const key =
            localStorage.key(index);

        if(key && isStudyHubStorageKey(key)){

            entries.push([
                key,
                localStorage.getItem(key)
            ]);

        }

    }

    return entries;

}


function exportBackup(){

    try{

        const entries = new Map(getStudyHubStorageEntries());
        for(let index = 0; index < localStorage.length; index++){
            const cacheKey = localStorage.key(index);
            if(/^study_[\w-]+_tasks_synced$/.test(cacheKey)){
                const key = cacheKey.replace(/_synced$/, "");
                const saved = readJSON(cacheKey, []);
                const local = readJSON(key, []);
                const merged = new Map([...local, ...saved].map(task => [String(task.id), task]));
                entries.set(key, JSON.stringify([...merged.values()]));
            }
        }
        const backup = {
            format:BACKUP_FORMAT,
            version:BACKUP_VERSION,
            createdAt:new Date().toISOString(),
            data:[...entries]
        };

        const file = new Blob(
            [JSON.stringify(backup, null, 2)],
            {type:"application/json"}
        );

        const url =
            URL.createObjectURL(file);

        const link =
            document.createElement("a");

        link.href = url;
        link.download =
            `study-hub-backup-${new Date().toISOString().slice(0, 10)}.json`;

        document.body.appendChild(link);
        link.click();
        link.remove();

        setTimeout(
            () => URL.revokeObjectURL(url),
            1000
        );

        toast(
            "Copia de seguridad descargada."
        );

    }catch(error){

        console.error(
            "No se pudo crear la copia de seguridad:",
            error
        );

        toast(
            "No se pudo crear la copia de seguridad."
        );

    }

}


function validateBackup(backup){

    if(
        !backup ||
        backup.format !== BACKUP_FORMAT ||
        backup.version !== BACKUP_VERSION ||
        !Array.isArray(backup.data)
    ){

        return false;

    }

    const keys = new Set();

    return backup.data.every(
        entry => {

            if(
                !Array.isArray(entry) ||
                entry.length !== 2 ||
                typeof entry[0] !== "string" ||
                typeof entry[1] !== "string" ||
                !isStudyHubStorageKey(entry[0]) ||
                keys.has(entry[0])
            ){

                return false;

            }

            keys.add(entry[0]);

            return true;

        }
    );

}


function replaceStudyHubStorage(entries){

    const previousEntries =
        getStudyHubStorageEntries();

    try{

        previousEntries.forEach(
            ([key]) =>
                localStorage.removeItem(key)
        );

        entries.forEach(
            ([key, value]) =>
                localStorage.setItem(key, value)
        );

    }catch(error){

        try{

            getStudyHubStorageEntries().forEach(
                ([key]) =>
                    localStorage.removeItem(key)
            );

            previousEntries.forEach(
                ([key, value]) =>
                    localStorage.setItem(key, value)
            );

        }catch(rollbackError){

            console.error(
                "No se pudieron recuperar los datos anteriores tras fallar la restauración:",
                rollbackError
            );

        }

        throw error;

    }

}


async function restoreBackupFile(file){

    try{

        const backup =
            JSON.parse(await file.text());

        if(!validateBackup(backup)){

            toast(
                "El archivo no es una copia válida de Study Hub."
            );

            return;

        }

        if(
            !confirm(
                "Restaurar esta copia reemplazará todas las cuentas y los datos actuales de Study Hub en este navegador. ¿Quieres continuar?"
            )
        ){

            return;

        }

        replaceStudyHubStorage(backup.data);

        location.reload();

    }catch(error){

        console.error(
            "No se pudo restaurar la copia de seguridad:",
            error
        );

        toast(
            "No se pudo leer o restaurar la copia de seguridad."
        );

    }

}


/* =========================
   CARGAR DATOS
========================= */

function loadUserData(){

    tasks =
        readJSON(
            accountKey("tasks_synced"),
            readJSON(accountKey("tasks"), [])
        );

    boardData =
        localStorage.getItem(
            accountKey("board")
        ) || "";

}


/* =========================
   INICIALIZACIÓN
========================= */

document.addEventListener(
    "DOMContentLoaded",
    async () => {

        setupVcciCompanion();
        window.addEventListener("focus", () => {
            if(document.getElementById("app").classList.contains("active")){
                syncTasks();
            }
        });
        setupNavigation();
        setupStudyTracking();

        setupFilters();

        setupCanvas();

        await restoreServerSession();

        const activeAccount =
            accounts.find(
                account =>
                    String(account.id) ===
                    String(currentAccount)
            );

        if(!activeAccount){
            currentAccount = null;
            localStorage.removeItem("studyCurrentAccount");
        }

        loadUserData();

        loadProfile();

        renderAccounts();

        renderAll();

        renderStudyUser();

        renderClasses();

        document
            .getElementById("backupFileInput")
            .addEventListener(
                "change",
                event => {

                    const input =
                        event.currentTarget;

                    const file =
                        input.files[0];

                    if(file){
                        restoreBackupFile(file);
                    }

                    input.value = "";

                }
            );

        if(currentAccount && document.getElementById("landing").style.display !== "none"){
            enterApp();
        }

    }
);

function setupVcciCompanion(){
    const button = document.getElementById("vcciButton");
    const message = document.getElementById("vcciMessage");
    const phrases = [
        "Cada intento cuenta. Hoy puedes llegar más lejos.",
        "Una buena pregunta puede cambiarlo todo.",
        "Empieza por lo fácil. El resto se aclara en el camino.",
        "Si cuesta, vamos paso a paso.",
        "Haz una pausa y vuelve con una idea nueva.",
        "Tu curiosidad también hace la tarea.",
        "Intenta explicarlo con tus propias palabras.",
        "Un error puede darte justo la pista que faltaba.",
        "Diez minutos de estudio también cuentan.",
        "Prueba un ejemplo. A veces ahí se entiende todo.",
        "Celebra eso que hoy ya sabes hacer.",
        "Lo que practicas hoy, mañana sale más fácil.",
        "¿Y si lo dibujas? Dale otra forma a la idea.",
        "Cada cosa que aprendes abre una pregunta nueva."
    ];
    const limaDate = new Intl.DateTimeFormat("en", {
        timeZone: "America/Lima",
        year: "numeric",
        month: "numeric",
        day: "numeric"
    });
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let currentDay;
    let phraseIndex;
    let jump;
    let reveal;

    function showPhrase(animate = false){
        reveal?.cancel();
        message.textContent = phrases[phraseIndex];
        if(animate && !reducedMotion.matches){
            reveal = message.animate([
                { opacity: 0, transform: "translateY(7px)", filter: "blur(3px)" },
                { opacity: 1, transform: "translateY(0)", filter: "blur(0)" }
            ], { duration: 340, easing: "ease-out" });
        }
    }

    function updateDailyPhrase(){
        const { year, month, day } = Object.fromEntries(
            limaDate.formatToParts().map(({ type, value }) => [type, Number(value)])
        );
        const dayNumber = Date.UTC(year, month - 1, day) / 86400000;
        if(dayNumber === currentDay) return;

        const animate = currentDay !== undefined;
        currentDay = dayNumber;
        phraseIndex = dayNumber % phrases.length;
        showPhrase(animate);
    }

    updateDailyPhrase();
    window.setInterval(updateDailyPhrase, 30000);
    document.addEventListener("visibilitychange", updateDailyPhrase);

    button.addEventListener("click", () => {
        updateDailyPhrase();
        phraseIndex = (phraseIndex + 1) % phrases.length;
        showPhrase(true);

        jump?.cancel();
        if(!reducedMotion.matches){
            jump = button.animate([
                { transform: "translateY(0) scale(1)", easing: "ease-out" },
                { transform: "translateY(-23px) scale(.97, 1.04)", offset: .42, easing: "ease-in" },
                { transform: "translateY(0) scale(1.06, .94)", offset: .78, easing: "ease-out" },
                { transform: "translateY(0) scale(1)" }
            ], { duration: 460 });
        }
    });
}


/* =========================
   ENTRAR
========================= */

function enterApp(){

    const account =
        accounts.find(
            item =>
                String(item.id) ===
                String(currentAccount)
        );

    if(!account || verifiedAccountId !== String(account.id)){
        showAccessMode("register");
        return;
    }

    document.getElementById(
        "landing"
    ).style.display = "none";

    document.getElementById("access").hidden = true;
    const app = document.getElementById("app");
    const profile = document.getElementById("page-profile");
    if(account.accountType === "teacher"){
        app.classList.remove("active");
        profile.classList.remove("page", "active");
        document.getElementById("teacherAccountProfile").append(profile);
        openTeacherPortal(account);
        return;
    }

    const isStudent = account.accountType === "student";
    document.getElementById("teacherPortal").hidden = true;
    profile.classList.add("page");
    app.querySelector(".main").append(profile);
    document.getElementById("workspaceRole").textContent = accountTypeName(account.accountType);
    document.getElementById("studentClassesNav").hidden = !isStudent;
    document.getElementById("studyWelcomeTitle").textContent = isStudent
        ? "Organiza tus tareas y estudia de una forma más inteligente."
        : "Organiza tus metas y aprende a tu ritmo.";
    document.getElementById("studyWelcomeDescription").textContent = isStudent
        ? "Todo lo esencial de tu vida escolar en un solo lugar."
        : "Planifica tus pendientes y lleva un registro de tus sesiones de estudio.";
    app.classList.add("active");
    showPage("home", true);
    syncTasks();
    trackingAccount = String(account.id);
    refreshStudyTime();
}

function showLanding(){

    resetLearningSession();
    resetClassroom();
    resetStudyAi();
    document.getElementById("app").classList.remove("active");
    document.getElementById("access").hidden = true;
    document.getElementById("teacherPortal").hidden = true;
    document.getElementById("landing").style.display = "";

}

function openTeacherPortal(account){
    document.getElementById("teacherWelcomeTitle").textContent = `Hola, ${account.name}`;
    document.getElementById("teacherPortal").hidden = false;
    showTeacherPage("home");
}

function showTeacherPage(page){
    const portal = document.getElementById("teacherPortal");
    const selectedButton = portal.querySelector(`[data-teacher-page="${page}"]`);
    portal.querySelectorAll(".teacher-page").forEach(section => {
        section.hidden = section.id !== `teacher-page-${page}`;
    });
    portal.querySelectorAll("[data-teacher-page]").forEach(button => {
        if(button === selectedButton){
            button.setAttribute("aria-current", "page");
        }else{
            button.removeAttribute("aria-current");
        }
    });

    const heading = document.getElementById("teacherPageHeading");
    heading.textContent = selectedButton.lastChild.textContent.trim();
    heading.focus();
    window.scrollTo(0, 0);
    if(page === "progress" || page === "assignments" || page === "students") renderClasses();
}

function showAccountServiceStatus(message){
    const status = document.getElementById("accountServiceStatus");
    status.textContent = message;
    status.hidden = !message;
}

function showAccessMode(mode){

    const selectedMode =
        mode === "login"
            ? "login"
            : "register";

    document.querySelectorAll(".password-toggle").forEach(
        button => {
            const input = button.previousElementSibling;

            input.type = "password";
            button.setAttribute("aria-pressed", "false");
            button.setAttribute("aria-label", "Mostrar contraseña");
            button.setAttribute("title", "Mostrar contraseña");
        }
    );

    document.getElementById("landing").style.display = "none";
    document.getElementById("app").classList.remove("active");
    document.getElementById("teacherPortal").hidden = true;
    document.getElementById("access").hidden = false;
    if(location.protocol === "file:"){
        showAccountServiceStatus("Para guardar tu cuenta, ejecuta study_hub.py desde la terminal.");
    }

    const registering =
        selectedMode === "register";

    document.getElementById("registerForm").hidden = !registering;
    document.getElementById("loginForm").hidden = registering;
    document.getElementById("registerTab").setAttribute(
        "aria-selected",
        String(registering)
    );
    document.getElementById("loginTab").setAttribute(
        "aria-selected",
        String(!registering)
    );
    document.getElementById("accessTitle").textContent =
        registering ? "Crear cuenta" : "Iniciar sesión";
    document.getElementById("accessDescription").textContent =
        registering
            ? "Regístrate para empezar a usar Study Hub."
            : "Ingresa con tu correo y contraseña.";

    const firstInput =
        document.querySelector(
            registering
                ? "#registerForm input"
                : "#loginForm input"
        );

    if(firstInput){
        firstInput.focus();
    }

}

function togglePasswordVisibility(inputId, button){

    const input =
        document.getElementById(inputId);

    if(!input){
        return;
    }

    const shouldReveal =
        input.type === "password";

    input.type =
        shouldReveal ? "text" : "password";

    button.setAttribute(
        "aria-pressed",
        String(shouldReveal)
    );
    button.setAttribute(
        "aria-label",
        shouldReveal ? "Ocultar contraseña" : "Mostrar contraseña"
    );
    button.setAttribute(
        "title",
        shouldReveal ? "Ocultar contraseña" : "Mostrar contraseña"
    );

}

async function registerAccount(event){
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    if(button.disabled) return;
    const password = document.getElementById("registerPassword").value;
    if(password !== document.getElementById("registerPasswordConfirm").value){
        toast("Las contrase\u00f1as no coinciden.");
        return;
    }
    const accountType = document.querySelector('input[name="accountType"]:checked')?.value;
    button.disabled = true;
    try{
        const {account} = await authRequest("register", "POST", {
            name:document.getElementById("registerName").value.trim(),
            email:document.getElementById("registerEmail").value.trim().toLowerCase(),
            grade:document.getElementById("registerGrade").value,
            password,
            accountType
        });
        rememberServerAccount(account);
        showAccountServiceStatus("");
        form.reset();
        document.getElementById("loginEmail").value = account.email;
        showAccessMode("login");
        toast("Cuenta guardada en el servidor. Ya puedes iniciar sesi\u00f3n.");
    }catch(error){
        toast(error.message);
    }finally{
        button.disabled = false;
    }
}

async function loginAccount(event){
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    if(button.disabled) return;
    button.disabled = true;
    try{
        const {account} = await authRequest("login", "POST", {
            email:document.getElementById("loginEmail").value.trim().toLowerCase(),
            password:document.getElementById("loginPassword").value
        });
        rememberServerAccount(account);
        showAccountServiceStatus("");
        currentAccount = String(account.id);
        verifiedAccountId = currentAccount;
        localStorage.setItem("studyCurrentAccount", currentAccount);
        loadUserData();
        loadProfile();
        renderAccounts();
        renderAll();
        renderStudyUser();
        renderClasses();
        undoStack = [];
        redoStack = [];
        form.reset();
        enterApp();
        toast("Sesi\u00f3n iniciada correctamente.");
    }catch(error){
        toast(error.message);
    }finally{
        button.disabled = false;
    }
}


function setupNavigation(){

    document
        .querySelectorAll(".nav")
        .forEach(button => {

            button.addEventListener(
                "click",
                () => {

                    showPage(
                        button.dataset.page
                    );

                    document
                        .getElementById("sidebar")
                        .classList.remove("open");

                }
            );

        });

}


function showPage(
    page,
    fromHistory = false
){

    if(
        !fromHistory &&
        page !== currentPage
    ){

        historyPages =
            historyPages.slice(
                0,
                historyIndex + 1
            );

        historyPages.push(page);

        historyIndex++;

    }

    currentPage = page;

    document
        .querySelectorAll(".page")
        .forEach(section => {

            section.classList.remove("active");

        });

    const target =
        document.getElementById(
            "page-" + page
        );

    if(target){
        target.classList.add("active");
    }

    document
        .querySelectorAll(".nav")
        .forEach(button => {

            button.classList.toggle(
                "active",
                button.dataset.page === page
            );

        });

    const names = {

        home:[
            "Inicio",
            "Tu centro de estudio."
        ],

        organizer:[
            "Organizador",
            "Un espacio para planificar tu estudio."
        ],

        pending:[
            "Pendientes",
            "Tareas que todavía debes completar."
        ],

        learning:[
            "Aprendizaje",
            "Ideas y estrategias para aprender mejor."
        ],

        practice:[
            "Práctica",
            "Materiales, mini exámenes y ejercicios por materia."
        ],

        board:[
            "Pizarra",
            "Escribe y dibuja tus ideas."
        ],

        ai:[
            "Asistente de estudio",
            "Resuelve tus dudas con VCCI AI."
        ],

        classes:[
            "Clases",
            "Consulta las clases a las que estás inscrito."
        ],

        performance:[
            "Rendimiento",
            "Consulta tu progreso y el tiempo registrado automáticamente."
        ],

        profile:[
            "Perfil",
            "Tu cuenta y preferencias."
        ],

        coming:[
            "Próximamente",
            "Nuevas funciones de Study Hub."
        ],

    };

    if(names[page]){

        document.getElementById(
            "title"
        ).textContent =
            names[page][0];

        document.getElementById(
            "description"
        ).textContent =
            names[page][1];

    }

    if(page === "board"){

        requestAnimationFrame(
            () => {

                resizeCanvas(true);

            }
        );

    }

    if(page === "practice" && trackingAccount){
        openPractice();
    }
    if(page === "classes") renderClasses();

}


function toggleMenu(){

    document
        .getElementById("sidebar")
        .classList.toggle("open");

}


/* =========================
   TAREAS
========================= */

async function syncTasks(change){
    const accountId = verifiedAccountId;
    if(!accountId) return false;
    if(taskRequests.has(accountId)){
        if(change) toast("Espera a que terminen de sincronizarse las tareas.");
        return false;
    }

    const legacyKey = accountKey("tasks");
    const cacheKey = accountKey("tasks_synced");
    taskRequests.add(accountId);
    try{
        const local = readJSON(legacyKey, null);
        let result;
        if(Array.isArray(local) && local.length){
            result = await authRequest("tasks", "POST", {
                accountId,
                tasks:local.map(task => ({...task, id:String(task.id)}))
            });
        }
        if(change && verifiedAccountId === accountId){
            result = await authRequest(change.path, change.method, {...change.body, accountId});
        }
        if(!result) result = await authRequest("tasks");
        if(result.accountId !== accountId || verifiedAccountId !== accountId) return false;

        tasks = result.tasks;
        try{
            writeJSON(cacheKey, tasks);
            localStorage.removeItem(legacyKey);
        }catch(error){
            console.warn("No se pudo guardar la copia local de las tareas.", error);
        }
        renderAll();
        return true;
    }catch(error){
        if(verifiedAccountId === accountId) toast(error.message);
        return false;
    }finally{
        taskRequests.delete(accountId);
    }
}


function openTask(){

    draftTaskId = crypto.randomUUID();
    document
        .getElementById("taskModal")
        .classList.add("open");

}


function closeTask(){

    document
        .getElementById("taskModal")
        .classList.remove("open");

}


async function createTask(){

    const name =
        document
            .getElementById("taskName")
            .value
            .trim();

    if(!name){

        toast(
            "Escribe el nombre de la tarea."
        );

        return;

    }

    const task = {
        id:draftTaskId,

        name:name,

        subject:
            document
                .getElementById("taskSubject")
                .value,

        date:
            document
                .getElementById("taskDate")
                .value,

        completed:false

    };
    const saved = await syncTasks({path:"tasks", method:"POST", body:{tasks:[task]}});
    if(!saved) return;

    document.getElementById(
        "taskName"
    ).value = "";

    document.getElementById(
        "taskDate"
    ).value = "";

    closeTask();

    toast(
        "Tarea creada."
    );

}


async function toggleTask(id){
    const task = tasks.find(item => String(item.id) === id);
    if(task){
        await syncTasks({
            path:`tasks/${id}`,
            method:"PATCH",
            body:{completed:!task.completed}
        });
    }
}


async function deleteTask(id){
    if(await syncTasks({path:`tasks/${id}`, method:"DELETE"})){
        toast("Tarea eliminada.");
    }
}


/* =========================
   ORDENAR
========================= */

function sortTasks(list){

    return [...list].sort(
        (a,b) => {

            if(!a.date && !b.date){
                return 0;
            }

            if(!a.date){
                return 1;
            }

            if(!b.date){
                return -1;
            }

            return (
                new Date(a.date) -
                new Date(b.date)
            );

        }
    );

}


/* =========================
   MOSTRAR TAREAS
========================= */

function taskHTML(task){
    const id = JSON.stringify(String(task.id));
    if(!/^[0-9]{1,16}$|^[a-f0-9-]{36}$/.test(String(task.id))) return "";

    const safeName =
        escapeHTML(task.name);

    const safeSubject =
        escapeHTML(task.subject);

    return `

        <div class="task ${task.completed ? "done" : ""}">

            <button
                class="check ${task.completed ? "done" : ""}"
                aria-label="${task.completed ? "Marcar como pendiente" : "Marcar como completada"}"
                onclick='toggleTask(${id})'>

                ${task.completed ? "✓" : ""}

            </button>

            <div class="task-info">

                <div class="task-name">
                    ${safeName}
                </div>

                <div class="task-meta">

                    <span>
                        ${safeSubject}
                    </span>

                    <span>
                        ${
                            task.date
                            ? formatDate(task.date)
                            : "Sin fecha"
                        }
                    </span>

                </div>

            </div>

            <button
                class="delete"
                aria-label="Eliminar tarea"
                onclick='deleteTask(${id})'>

                ×

            </button>

        </div>

    `;

}


function renderTasks(){

    let filtered = tasks;

    if(currentFilter === "pending"){

        filtered =
            tasks.filter(
                task => !task.completed
            );

    }

    if(currentFilter === "completed"){

        filtered =
            tasks.filter(
                task => task.completed
            );

    }

    filtered =
        sortTasks(filtered);

    document.getElementById(
        "organizerTasks"
    ).innerHTML =

        filtered.length

        ? filtered.map(taskHTML).join("")

        : `
            <div class="card">
                No hay tareas aquí.
            </div>
        `;


    const pending =
        sortTasks(
            tasks.filter(
                task => !task.completed
            )
        );


    document.getElementById(
        "pendingTasks"
    ).innerHTML =

        pending.length

        ? pending.map(taskHTML).join("")

        : `
            <div class="card">
                No tienes tareas pendientes.
            </div>
        `;


    const nextTasks =
        pending.slice(0,4);


    document.getElementById(
        "homeTasks"
    ).innerHTML =

        nextTasks.length

        ? nextTasks.map(taskHTML).join("")

        : `
            <div class="card">
                No tienes tareas próximas.
            </div>
        `;


    document.getElementById(
        "pendingCount"
    ).textContent =
        pending.length;

}


function setupFilters(){

    document
        .querySelectorAll(".filter")
        .forEach(button => {

            button.addEventListener(
                "click",
                () => {

                    document
                        .querySelectorAll(".filter")
                        .forEach(
                            item =>
                                item.classList.remove("active")
                        );

                    button.classList.add("active");

                    currentFilter =
                        button.dataset.filter;

                    renderTasks();

                }
            );

        });

}


function formatDate(dateString){

    const date =
        new Date(
            dateString + "T00:00:00"
        );

    return date.toLocaleDateString(
        "es-PE",
        {
            day:"2-digit",
            month:"2-digit",
            year:"numeric"
        }
    );

}


function getDateKey(date){

    const year =
        date.getFullYear();

    const month =
        String(date.getMonth() + 1).padStart(2,"0");

    const day =
        String(date.getDate()).padStart(2,"0");

    return `${year}-${month}-${day}`;

}


function getWeekStart(date){

    const start =
        new Date(
            date.getFullYear(),
            date.getMonth(),
            date.getDate()
        );

    start.setDate(
        start.getDate() -
        (start.getDay() + 6) % 7
    );

    return start;

}


/* =========================
   RENDIMIENTO
========================= */

function updateStats(){

    const total =
        tasks.length;

    const completed =
        tasks.filter(
            task => task.completed
        ).length;

    const pending =
        total - completed;

    const percent =
        total
        ? Math.round(
            completed / total * 100
        )
        : 0;

    document.getElementById(
        "completedHome"
    ).textContent =
        completed;

    document.getElementById(
        "pendingHome"
    ).textContent =
        pending;

    document.getElementById(
        "percentageHome"
    ).textContent =
        percent + "%";

    document.getElementById(
        "performancePercent"
    ).textContent =
        percent + "%";

    document.getElementById(
        "performanceCompleted"
    ).textContent =
        completed;

    document.getElementById(
        "performancePending"
    ).textContent =
        pending;

    document.getElementById(
        "progress"
    ).style.width =
        percent + "%";

}


/* =========================
   HORAS
========================= */

function formatStudyTime(milliseconds){
    if(milliseconds > 0 && milliseconds < 60_000) return "<1 min";
    const minutes = Math.floor(milliseconds / 60_000);
    const remainder = minutes % 60;
    return minutes >= 60
        ? `${Math.floor(minutes / 60)} h${remainder ? ` ${remainder} min` : ""}`
        : `${minutes} min`;
}

function renderStudyTime(){
    const todayMs = recordedStudy.byDay[getDateKey(new Date())] || 0;
    document.getElementById("hoursHome").textContent = formatStudyTime(todayMs);
    document.getElementById("totalHours").textContent = formatStudyTime(recordedStudy.totalMs);
    document.getElementById("todayStudyTime").textContent = formatStudyTime(todayMs);
    renderChart();
}

async function refreshStudyTime(interval){
    const accountId = trackingAccount;
    if(!accountId) return;
    const status = document.getElementById("studyTrackingStatus");
    try{
        const summary = interval
            ? await authRequest("activity", "POST", interval, true)
            : await authRequest("activity");
        if(accountId !== trackingAccount || summary.totalMs < recordedStudy.totalMs) return;
        recordedStudy = summary;
        status.textContent = "";
        renderStudyTime();
    }catch(error){
        if(accountId === trackingAccount){
            status.textContent = "El servicio local no pudo guardar o consultar el tiempo en este momento.";
        }
    }
}

function flushStudyTime(pause = false){
    if(activeSince === null) return;
    const end = Math.min(performance.now(), lastStudyInput + STUDY_IDLE_MS);
    const start = Math.max(activeSince, end - STUDY_IDLE_MS);
    activeSince = pause || end === lastStudyInput + STUDY_IDLE_MS ? null : end;
    const startTimestamp = Math.round(performance.timeOrigin + start);
    const endTimestamp = Math.round(performance.timeOrigin + end);
    if(endTimestamp <= startTimestamp) return;
    return refreshStudyTime({
        start:startTimestamp,
        end:endTimestamp,
        offset:-new Date().getTimezoneOffset()
    });
}

function setupStudyTracking(){
    const noteActivity = event => {
        if(!event.isTrusted || !trackingAccount || document.hidden || !document.hasFocus()) return;
        if(event.type === "pointermove" && !event.buttons) return;
        const now = performance.now();
        if(activeSince === null || now - lastStudyInput >= STUDY_IDLE_MS){
            flushStudyTime(true);
            activeSince = now;
        }
        lastStudyInput = now;
    };
    for(const event of ["pointerdown", "pointermove", "keydown", "input", "wheel", "touchmove"]){
        document.addEventListener(event, noteActivity, {capture:true, passive:true});
    }
    window.setInterval(() => flushStudyTime(), 10_000);
    window.addEventListener("blur", () => flushStudyTime(true));
    window.addEventListener("pagehide", () => flushStudyTime(true));
    document.addEventListener("visibilitychange", () => {
        if(document.hidden) flushStudyTime(true);
        else if(trackingAccount) refreshStudyTime();
    });
}

function resetLearningSession(){
    trackingAccount = null;
    activeSince = null;
    lastStudyInput = null;
    recordedStudy = {byDay:{}, totalMs:0};
    chartWeekOffset = 0;
    document.getElementById("studyTrackingStatus").textContent = "";
    renderStudyTime();
    resetPractice();
}

function renderChart(){
    const chart = document.getElementById("chart");
    const weekStart = getWeekStart(new Date());
    weekStart.setDate(weekStart.getDate() + chartWeekOffset * 7);
    const days = DAYS.map((day, index) => {
        const date = new Date(weekStart);
        date.setDate(date.getDate() + index);
        const key = getDateKey(date);
        return {date, day, key, value:recordedStudy.byDay[key] || 0};
    });
    document.getElementById("chartWeekLabel").textContent =
        (chartWeekOffset === 0 ? "Esta semana · " : "") +
        formatDate(days[0].key) + " – " + formatDate(days[6].key);
    document.getElementById("nextChartWeek").disabled = chartWeekOffset === 0;

    const max = Math.max(1, ...days.map(day => day.value));
    chart.replaceChildren(...days.map(({date, day, key, value}) => {
        const container = document.createElement("div");
        container.className = "day";
        container.setAttribute("role", "listitem");
        container.setAttribute("aria-label", `${day} ${formatDate(key)}, ${formatStudyTime(value)}`);
        const duration = document.createElement("span");
        duration.className = "chart-duration";
        duration.textContent = formatStudyTime(value);
        const barArea = document.createElement("div");
        barArea.className = "barArea";
        const bar = document.createElement("div");
        bar.className = "bar";
        bar.style.height = `${value ? Math.max(4, value / max * 100) : 0}%`;
        bar.hidden = value === 0;
        barArea.append(bar);
        const label = document.createElement("span");
        label.className = "chart-day-label";
        label.textContent = `${day.slice(0, 3)} ${date.getDate()}`;
        container.append(duration, barArea, label);
        return container;
    }));
}

function changeChartWeek(direction){

    chartWeekOffset =
        Math.min(
            0,
            chartWeekOffset + direction
        );

    renderChart();

}


/* =========================
   PIZARRA
========================= */

function setupCanvas(){

    canvas =
        document.getElementById(
            "canvas"
        );

    if(!canvas){
        return;
    }

    ctx =
        canvas.getContext("2d");

    canvas.addEventListener(
        "pointerdown",
        startDraw
    );

    canvas.addEventListener(
        "pointermove",
        draw
    );

    canvas.addEventListener(
        "pointerup",
        stopDraw
    );

    canvas.addEventListener(
        "pointercancel",
        stopDraw
    );

    document.addEventListener(
        "pointerdown",
        event => {

            if(
                isBoardTextEditing() &&
                event.target !== document.getElementById("boardTextEditor")
            ){
                commitBoardText();
            }

        },
        true
    );

    window.addEventListener(
        "resize",
        () => {

            if(currentPage === "board"){
                resizeCanvas(true);
            }

        }
    );

}


function resizeCanvas(preserve = true){

    if(isBoardTextEditing()){
        commitBoardText();
    }

    if(
        !canvas ||
        canvas.clientWidth === 0 ||
        canvas.clientHeight === 0
    ){

        return;

    }

    const oldCanvas =
        document.createElement("canvas");

    oldCanvas.width =
        canvas.width;

    oldCanvas.height =
        canvas.height;

    if(
        preserve &&
        canvas.width &&
        canvas.height
    ){

        oldCanvas
            .getContext("2d")
            .drawImage(
                canvas,
                0,
                0
            );

    }

    canvas.width =
        canvas.clientWidth;

    canvas.height =
        canvas.clientHeight;

    ctx =
        canvas.getContext("2d");

    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    if(
        preserve &&
        oldCanvas.width &&
        oldCanvas.height
    ){

        ctx.drawImage(
            oldCanvas,
            0,
            0,
            oldCanvas.width,
            oldCanvas.height,
            0,
            0,
            canvas.width,
            canvas.height
        );

    }
    else if(boardData){

        const image =
            new Image();

        image.onload = () => {

            ctx.drawImage(
                image,
                0,
                0,
                canvas.width,
                canvas.height
            );

        };

        image.src =
            boardData;

    }

}


function point(event){

    const rect =
        canvas.getBoundingClientRect();

    return {

        x:
            event.clientX -
            rect.left,

        y:
            event.clientY -
            rect.top

    };

}


function isBoardTextEditing(){

    const editor =
        document.getElementById("boardTextEditor");

    return Boolean(
        editor &&
        !editor.classList.contains("hidden")
    );

}


function hideBoardTextEditor(){

    const editor =
        document.getElementById("boardTextEditor");

    if(editor){
        editor.classList.add("hidden");
    }

}


function commitBoardText(){

    const editor =
        document.getElementById("boardTextEditor");

    if(
        !editor ||
        editor.classList.contains("hidden") ||
        !canvas ||
        !ctx
    ){
        return;
    }

    const text =
        editor.value.trim();

    hideBoardTextEditor();

    if(!text){
        editor.value = "";
        return;
    }

    const position = {
        x:parseFloat(editor.style.left),
        y:parseFloat(editor.style.top)
    };

    const fontSize =
        parseFloat(editor.style.fontSize);

    const color =
        editor.style.color;

    undoStack.push(
        canvas.toDataURL()
    );

    if(undoStack.length > 30){
        undoStack.shift();
    }

    redoStack = [];

    const textX =
        Math.min(
            position.x,
            Math.max(8,canvas.width - 24)
        );

    const textY =
        Math.min(
            position.y,
            Math.max(8,canvas.height - fontSize - 8)
        );

    const maxWidth =
        Math.max(
            20,
            canvas.width - textX - 8
        );

    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = color;
    ctx.font =
        `${fontSize}px "Segoe UI", Arial, sans-serif`;
    ctx.textBaseline = "top";

    let lineNumber = 0;
    const lineHeight = fontSize * 1.35;

    text.split(/\r?\n/).forEach(line => {

        let currentLine = "";

        line.split(/\s+/).forEach(word => {

            const candidate =
                currentLine
                ? currentLine + " " + word
                : word;

            if(
                currentLine &&
                ctx.measureText(candidate).width > maxWidth
            ){

                ctx.fillText(
                    currentLine,
                    textX,
                    textY + lineNumber * lineHeight,
                    maxWidth
                );

                lineNumber++;
                currentLine = word;

            }else{

                currentLine = candidate;

            }

        });

        if(currentLine){

            ctx.fillText(
                currentLine,
                textX,
                textY + lineNumber * lineHeight,
                maxWidth
            );

            lineNumber++;

        }

    });

    ctx.restore();

    boardData =
        canvas.toDataURL();

    localStorage.setItem(
        accountKey("board"),
        boardData
    );

    editor.value = "";

}


function cancelBoardText(){

    const editor =
        document.getElementById("boardTextEditor");

    if(editor){
        editor.value = "";
        hideBoardTextEditor();
    }

}


function openBoardTextEditor(event){

    const editor =
        document.getElementById("boardTextEditor");

    if(
        !editor ||
        !canvas
    ){
        return;
    }

    if(isBoardTextEditing()){
        commitBoardText();
    }

    const position =
        point(event);

    const fontSize =
        Math.max(
            12,
            Math.min(
                48,
                Number(
                    document.getElementById("size").value
                ) * 4
            )
        );

    const left =
        Math.min(
            Math.max(position.x, 8),
            Math.max(8, canvas.clientWidth - 90)
        );

    const top =
        Math.min(
            Math.max(position.y, 8),
            Math.max(8, canvas.clientHeight - fontSize * 1.5)
        );

    editor.value = "";
    editor.style.left = `${left}px`;
    editor.style.top = `${top}px`;
    editor.style.width =
        `${Math.max(70, canvas.clientWidth - left - 12)}px`;
    editor.style.fontSize = `${fontSize}px`;
    editor.style.lineHeight = "1.35";
    editor.style.color =
        document.getElementById("color").value;
    editor.style.height = `${fontSize * 1.5}px`;
    editor.classList.remove("hidden");

    editor.oninput = () => {
        editor.style.height = "auto";
        editor.style.height =
            `${Math.max(fontSize * 1.5, editor.scrollHeight)}px`;
    };

    editor.onkeydown = keyEvent => {
        if(keyEvent.key === "Escape"){
            keyEvent.preventDefault();
            cancelBoardText();
        }
    };

    setTimeout(
        () => editor.focus(),
        0
    );

}


function startDraw(event){

    if(
        !canvas ||
        canvas.clientWidth === 0
    ){

        return;

    }

    if(tool === "text"){
        openBoardTextEditor(event);
        return;

    }

    drawing = true;

    canvas.setPointerCapture(
        event.pointerId
    );

    undoStack.push(
        canvas.toDataURL()
    );

    if(
        undoStack.length > 30
    ){

        undoStack.shift();

    }

    redoStack = [];

    const position =
        point(event);

    ctx.beginPath();

    ctx.moveTo(
        position.x,
        position.y
    );

}


function draw(event){

    if(!drawing){
        return;
    }

    const position =
        point(event);

    ctx.lineWidth =
        Number(
            document.getElementById(
                "size"
            ).value
        );

    ctx.globalCompositeOperation =
        tool === "eraser"
        ? "destination-out"
        : "source-over";

    ctx.strokeStyle =
        document.getElementById(
            "color"
        ).value;

    ctx.lineTo(
        position.x,
        position.y
    );

    ctx.stroke();

}


function stopDraw(){

    if(!drawing){
        return;
    }

    drawing = false;

    ctx.beginPath();

    boardData =
        canvas.toDataURL();

    localStorage.setItem(
        accountKey("board"),
        boardData
    );

}


function setTool(value){

    if(
        value !== "text" &&
        isBoardTextEditing()
    ){
        commitBoardText();
    }

    tool = value;

    [
        ["pen","pen"],
        ["eraser","eraser"],
        ["textTool","text"]
    ].forEach(([id,toolName]) => {

        document
            .getElementById(id)
            .classList.toggle(
                "active",
                value === toolName
            );

    });

    canvas.style.cursor =
        value === "text"
        ? "text"
        : "crosshair";

}


function restoreImage(data){

    const image =
        new Image();

    image.onload = () => {

        ctx.clearRect(
            0,
            0,
            canvas.width,
            canvas.height
        );

        ctx.drawImage(
            image,
            0,
            0,
            canvas.width,
            canvas.height
        );

        boardData =
            canvas.toDataURL();

        localStorage.setItem(
            accountKey("board"),
            boardData
        );

    };

    image.src = data;

}


function undo(){

    if(isBoardTextEditing()){
        commitBoardText();
    }

    if(!undoStack.length){

        toast(
            "No hay nada para deshacer."
        );

        return;

    }

    redoStack.push(
        canvas.toDataURL()
    );

    restoreImage(
        undoStack.pop()
    );

}


function redo(){

    if(isBoardTextEditing()){
        commitBoardText();
    }

    if(!redoStack.length){

        toast(
            "No hay nada para rehacer."
        );

        return;

    }

    undoStack.push(
        canvas.toDataURL()
    );

    restoreImage(
        redoStack.pop()
    );

}


function clearCanvas(){

    if(isBoardTextEditing()){
        commitBoardText();
    }

    if(
        !confirm(
            "¿Limpiar toda la pizarra?"
        )
    ){

        return;

    }

    undoStack.push(
        canvas.toDataURL()
    );

    redoStack = [];

    ctx.clearRect(
        0,
        0,
        canvas.width,
        canvas.height
    );

    boardData = "";

    localStorage.removeItem(
        accountKey("board")
    );

    toast(
        "Pizarra limpiada."
    );

}


/* =========================
   CUENTAS DEL PERFIL
========================= */

async function saveAccount(){

    const account =
        accounts.find(
            item =>
                String(item.id) ===
                String(currentAccount)
        );

    if(!account){
        toast("Inicia sesión para editar tu perfil.");
        showAccessMode("login");
        return;
    }

    const name =
        document
            .getElementById("nameInput")
            .value
            .trim();

    const email =
        document
            .getElementById("emailInput")
            .value
            .trim()
            .toLowerCase();

    const emailInput =
        document.getElementById("emailInput");

    const grade =
        document
            .getElementById("gradeInput")
            .value;

    if(
        !name ||
        !email ||
        !emailInput.checkValidity()
    ){

        toast(
            "Completa un nombre y correo válido."
        );

        return;

    }

    const duplicateEmail =
        accounts.find(
            item =>
                item.email === email &&
                String(item.id) !== String(account.id)
        );

    if(duplicateEmail){
        toast("Ese correo ya está asociado a otra cuenta.");
        return;
    }

    try{
        const result = await authRequest("me", "PATCH", {name,email,grade});
        Object.assign(account, result.account);
    }catch(error){
        toast(error.message);
        return;
    }

    studyUsers.forEach(
        user => {
            if(
                String(user.accountId) === String(account.id) ||
                user.email === emailInput.dataset.previousEmail
            ){
                user.name = name;
                user.email = email;
                user.accountId = String(account.id);
            }
        }
    );

    writeJSON(
        "studyAccounts",
        accounts
    );

    writeJSON("studyUsers", studyUsers);
    emailInput.dataset.previousEmail = email;
    currentAccount =
        String(account.id);

    localStorage.setItem(
        "studyCurrentAccount",
        currentAccount
    );

    loadUserData();

    loadProfile();

    renderAccounts();

    renderAll();
    renderStudyUser();
    renderClasses();

    requestAnimationFrame(
        () => {

            if(currentPage === "board"){
                resizeCanvas(false);
            }

        }
    );

    toast(
        "Perfil actualizado correctamente."
    );

}


/* =========================
   ELIMINAR CUENTA
========================= */

async function deleteCurrentAccount(){

    if(!currentAccount){

        toast(
            "No hay una cuenta activa."
        );

        return;

    }

    const account =
        accounts.find(
            item =>
                String(item.id) ===
                String(currentAccount)
        );

    if(!account){
        return;
    }

    const confirmed =
        confirm(
            `¿Seguro que quieres eliminar la cuenta de "${account.name}"? También se eliminarán su tiempo registrado, sus materiales y preguntas de práctica, y sus tareas y pizarra de este navegador.`
        );

    if(!confirmed){
        return;
    }

    try{
        await authRequest("me", "DELETE");
        verifiedAccountId = null;
    }catch(error){
        toast(error.message);
        return;
    }

    const prefix =
        "study_" +
        currentAccount +
        "_";

    const keysToDelete = [
        prefix + "tasks",
        prefix + "tasks_synced",
        prefix + "hours",
        prefix + "activity",
        prefix + "board"
    ];

    keysToDelete.forEach(
        key =>
            localStorage.removeItem(key)
    );

    accounts =
        accounts.filter(
            item =>
                String(item.id) !==
                String(currentAccount)
        );

    writeJSON(
        "studyAccounts",
        accounts
    );

    currentAccount = null;

    localStorage.removeItem(
        "studyCurrentAccount"
    );

    showLanding();

    tasks = [];

    boardData = "";

    undoStack = [];

    redoStack = [];

    if(canvas && ctx){

        ctx.clearRect(
            0,
            0,
            canvas.width,
            canvas.height
        );

    }

    loadProfile();

    renderAccounts();

    renderAll();

    toast(
        "Cuenta eliminada."
    );

}


/* =========================
   PERFIL
========================= */

function loadProfile(){

    const account =
        accounts.find(
            item =>
                String(item.id) ===
                String(currentAccount)
        );

    if(!account){

        document.getElementById(
            "profileName"
        ).textContent =
            "Sin cuenta";

        document.getElementById(
            "profileInfo"
        ).textContent =
            "Crea una cuenta para guardar tus datos por separado.";

        document.getElementById(
            "avatar"
        ).textContent =
            "S";

        document.getElementById(
            "nameInput"
        ).value = "";

        document.getElementById(
            "emailInput"
        ).value = "";
        document.getElementById("emailInput").dataset.previousEmail = "";
        document.getElementById("gradeInput").value = "";

        return;

    }

    document.getElementById(
        "profileName"
    ).textContent =
        account.name;

    if(account.accountType === "teacher"){
        document.getElementById("teacherWelcomeTitle").textContent = `Hola, ${account.name}`;
    }

    document.getElementById(
        "profileInfo"
    ).textContent =
        account.email +
        " · " +
        (account.grade || "Sin grado") +
        " · " +
        accountTypeName(account.accountType);

    document.getElementById(
        "avatar"
    ).textContent =
        account.name
            .charAt(0)
            .toUpperCase();

    document.getElementById(
        "nameInput"
    ).value =
        account.name;

    document.getElementById(
        "emailInput"
    ).value =
        account.email;
    document.getElementById("emailInput").dataset.previousEmail =
        account.email;

    document.getElementById(
        "gradeInput"
    ).value =
        account.grade;

}


function renderAccounts(){

    const box =
        document.getElementById(
            "accounts"
        );

    if(!accounts.length){

        box.innerHTML = `

            <p class="muted">
                Todavía no hay cuentas guardadas.
            </p>

        `;

        return;

    }

    box.innerHTML =
        accounts
            .map(
                account => `

                    <div
                        class="
                        account
                        ${
                            String(account.id) ===
                            String(currentAccount)
                            ? "selected"
                            : ""
                        }">

                        <div>

                            <strong style="font-size:12px">
                                ${escapeHTML(account.name)}
                            </strong>

                            <div class="muted">
                                ${escapeHTML(account.email)}
                            </div>

                            <div
                                class="muted"
                                style="margin-top:3px">
                                ${escapeHTML(account.grade || "Sin grado")} ·
                                ${escapeHTML(accountTypeName(account.accountType))}
                            </div>

                        </div>

                        <button
                            class="secondary"
                            onclick="selectAccount('${String(account.id)}')">
                            Iniciar sesión
                        </button>

                    </div>

                `
            )
            .join("");

}


async function selectAccount(id){

    const account =
        accounts.find(
            item => String(item.id) === String(id)
        );

    if(!account){
        toast("No se encontró esa cuenta.");
        return;
    }

    await flushStudyTime(true);
    try{
        await authRequest("logout", "POST");
    }catch(error){
        toast(error.message);
        return;
    }
    verifiedAccountId = null;
    currentAccount = null;
    resetLearningSession();
    resetClassroom();
    resetStudyAi();
    localStorage.removeItem("studyCurrentAccount");
    document.getElementById("loginEmail").value = account.email;
    showAccessMode("login");

}


async function logout(){

    await flushStudyTime(true);
    try{
        await authRequest("logout", "POST");
    }catch(error){
        toast(error.message);
        return;
    }
    verifiedAccountId = null;

    currentAccount = null;

    localStorage.removeItem(
        "studyCurrentAccount"
    );

    loadUserData();

    loadProfile();

    renderAccounts();

    renderAll();

    showLanding();

    toast(
        "Sesión cerrada."
    );

}

function accountTypeName(accountType){

    const names = {
        teacher:"Profesor",
        student:"Estudiante",
        personal:"Usuario personal"
    };

    return names[accountType] || "Usuario personal";

}


function renderStudyUser(){
    const account = accounts.find(item => String(item.id) === verifiedAccountId);
    const student = account?.accountType === "student";
    document.getElementById("studentPanel").hidden = !student;
    document.getElementById("studentClassGuide").hidden = !student;
}


/* =========================
   SEGURIDAD BÁSICA
========================= */

function escapeHTML(text){

    const element =
        document.createElement("div");

    element.textContent =
        String(text ?? "");

    return element.innerHTML;

}


/* =========================
   ACTUALIZAR TODO
========================= */

function renderAll(){

    renderTasks();

    updateStats();

    renderChart();

}


/* =========================
   MENSAJES
========================= */

function toast(message){

    const element =
        document.getElementById(
            "toast"
        );

    element.textContent =
        message;

    element.classList.add(
        "show"
    );

    clearTimeout(
        window.__toastTimer
    );

    window.__toastTimer =
        setTimeout(
            () => {

                element.classList.remove(
                    "show"
                );

            },
            2200
        );

}
