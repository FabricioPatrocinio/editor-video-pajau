// Pajau: envio da live com barra de progresso, formato (minutos/segundos), opções do Short e botões de copiar.
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("pedido");
  if (form) setupRequest(form);

  // Tela "Entendi assim": trocar o formato troca a unidade da duração.
  document.querySelectorAll("#entendi input[name=formato]").forEach((radio) => radio.addEventListener("change", () => {
    const duration = document.getElementById("duracao");
    document.getElementById("dur-unit").textContent = radio.dataset.unit;
    duration.min = radio.dataset.min; duration.max = radio.dataset.max; duration.value = radio.dataset.value;
    document.getElementById("quantos").classList.toggle("d-none", radio.value !== "9:16");
  }));

  document.body.addEventListener("click", (event) => {
    const copy = event.target.closest("[data-copy], [data-copy-from]");
    if (copy) {
      const text = copy.dataset.copy ?? document.querySelector(copy.dataset.copyFrom)?.value ?? "";
      navigator.clipboard.writeText(text).then(() => {
        const old = copy.textContent; copy.textContent = "copiado ✓"; setTimeout(() => (copy.textContent = old), 1500);
      });
    }
    const pick = event.target.closest("[data-select]");
    if (pick) {
      document.querySelectorAll(".clip.sel").forEach((el) => el.classList.remove("sel"));
      pick.closest(".clip")?.classList.add("sel");
    }
  });
});

function setupRequest(form) {
  const $ = (id) => document.getElementById(id);
  const path = $("caminho"), button = $("analisar"), pick = $("escolher"), shown = $("escolhido"), status = $("cam-status");
  const isShort = () => form.querySelector("input[name=formato]:checked").value === "9:16";
  const layout = () => form.querySelector("input[name=layout]:checked").value;
  let layoutTouched = false, searched = "", timer;

  // A prévia do Short se atualiza sozinha: ao escolher o vídeo e a cada mudança no visual.
  const refresh = () => {
    clearTimeout(timer);
    if (path.value && isShort()) timer = setTimeout(() => htmx.trigger("#short-preview", "previa"), 250);
  };
  // Sem vídeo escolhido não há o que mostrar na prévia.
  const showOptions = () => {
    form.querySelectorAll(".only-short").forEach((el) =>
      el.classList.toggle("d-none", !isShort() || (el.id === "short-opts" && !path.value)));
    form.querySelectorAll(".only-video").forEach((el) => el.classList.toggle("d-none", isShort()));
  };
  const applyLayout = () => {
    const camera = layout() === "camera";
    form.querySelectorAll(".cam-box").forEach((el) => el.classList.toggle("d-none", !camera));
    $("zoom-box").classList.toggle("d-none", camera);
  };
  // Procura a webcam em segundo plano. Se achar, já liga "Câmera + jogo" (a não ser que a pessoa tenha escolhido).
  const searchCamera = async () => {
    const file = path.value;
    if (!file || !isShort() || searched === file) return;
    searched = file;
    status.textContent = "🔎 Procurando a sua câmera no vídeo…";
    const found = await fetch("/procurar-camera", { method: "POST", body: new URLSearchParams({ caminho: file }) })
      .then((r) => r.json()).catch(() => ({ cameras: 0 }));
    if (path.value !== file) return;
    status.textContent = found.cameras ? "📷 Achei a sua câmera." : "Não achei câmera neste vídeo.";
    if (!layoutTouched) {
      const wanted = found.cameras ? "camera" : "jogo";
      if (layout() !== wanted) { form.querySelector(`input[name=layout][value=${wanted}]`).checked = true; applyLayout(); }
    }
    refresh();
  };

  // O vídeo escolhido aparece com imagem e nome. O caminho vai escondido no formulário.
  const use = (file) => {
    if (!file) return;
    path.value = file;
    $("pick").classList.add("d-none");
    shown.classList.remove("d-none");
    shown.innerHTML = '<small class="muted">Abrindo o vídeo…</small>';
    htmx.ajax("POST", "/video-escolhido", { target: "#escolhido", values: { caminho: file } });
    $("short-preview").innerHTML = '<div class="spinner-border pj-spin"></div>';
    layoutTouched = false;
    showOptions();
    searchCamera();
  };
  shown.addEventListener("click", (e) => {
    if (!e.target.closest("[data-trocar]")) return;
    path.value = ""; searched = ""; status.textContent = "";
    shown.classList.add("d-none"); $("pick").classList.remove("d-none");
    showOptions();
  });
  pick.addEventListener("click", async () => {
    pick.disabled = true; pick.textContent = "Escolha o vídeo na janela que abriu…";
    const answer = await fetch("/escolher-arquivo", { method: "POST" }).then((r) => r.json()).catch(() => ({}));
    pick.disabled = false; pick.textContent = "📂 Escolher o vídeo no PC";
    $("sem-janela").classList.toggle("d-none", !answer.sem_janela);
    use(answer.caminho);
  });
  $("colar").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); use(e.target.value.trim()); } });
  $("recentes").addEventListener("click", (e) => use(e.target.closest("[data-path]")?.dataset.path));

  // Formato: a duração muda de unidade e as opções do Short aparecem.
  const duration = $("duracao");
  const applyFormat = () => {
    const radio = form.querySelector("input[name=formato]:checked");
    $("dur-unit").textContent = radio.dataset.unit;
    $("dur-hint").textContent = radio.dataset.hint;
    duration.min = radio.dataset.min; duration.max = radio.dataset.max; duration.value = radio.dataset.value;
    showOptions();
    searchCamera(); refresh();
  };
  form.querySelectorAll("input[name=formato]").forEach((r) => r.addEventListener("change", applyFormat));

  const label = (name, id, unit) => {
    const input = form.querySelector(`input[name=${name}]`);
    input.addEventListener("input", () => ($(id).textContent = input.value + unit));
  };
  label("zoom", "zoom-val", ""); label("camera", "cam-val", "%"); label("camera_altura", "cam-h-val", "%");
  form.querySelectorAll("input[name=layout]").forEach((r) => r.addEventListener("change", () => { layoutTouched = true; applyLayout(); }));
  ["layout", "zoom", "camera", "camera_altura", "canto", "seguir"].forEach((name) =>
    form.querySelectorAll(`[name=${name}]`).forEach((el) => el.addEventListener("change", refresh)));

  applyLayout(); applyFormat();

  // Pedidos anteriores: um clique devolve o texto e as opções. O vídeo só volta em "tentar de novo".
  const box = $("pedidos-json"), past = JSON.parse(box.textContent), field = (name) => form.querySelector(`[name=${name}]`);
  const reuse = (old, withVideo) => {
    ["pedido", "ignorar", "jogo"].forEach((name) => (field(name).value = old[name] || ""));
    if (withVideo) field("pular").value = old.pular || "";  // os tempos são de um vídeo só
    field("inteiro").checked = old.inteiro === "on";
    field("modo_estilo").checked = old.modo_estilo === "on";
    const format = form.querySelector(`input[name=formato][value="${old.formato}"]`);
    if (format) { format.checked = true; applyFormat(); }
    if (old.duracao) duration.value = old.duracao;
    if (old.quantidade) field("quantidade").value = old.quantidade;
    if (withVideo && old.caminho) path.value = old.caminho;
    keepDraft();
  };
  const toggleHistory = (open) => {
    $("historico").classList.toggle("d-none", !open);
    $("abrir-historico").setAttribute("aria-expanded", open);
  };
  $("abrir-historico")?.addEventListener("click", () => toggleHistory($("historico").classList.contains("d-none")));
  $("historico").addEventListener("click", (e) => {
    const item = e.target.closest("[data-past]");
    if (!item) return;
    reuse(past[item.dataset.past], false);
    toggleHistory(false);
    field("pedido").focus();
  });

  // Rascunho: fechou ou recarregou a página no meio, o texto continua lá.
  const keepDraft = () => { try { localStorage.setItem("pajau-rascunho", field("pedido").value); } catch {} };
  field("pedido").addEventListener("input", keepDraft);
  if (box.dataset.repetir === "1" && past.length) reuse(past[0], true);
  else { try { field("pedido").value ||= localStorage.getItem("pajau-rascunho") || ""; } catch {} }
  if (path.value) use(path.value);

  // Canal: Enter salva o canal (não manda o pedido), e quem esquece de salvar não perde o que digitou.
  let sendAfterChannel = false;
  form.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.closest("#canal-painel input")) { e.preventDefault(); $("salvar-canal").click(); }
  });
  document.body.addEventListener("htmx:afterSettle", (e) => {
    if (!sendAfterChannel || !$("canal")) return;
    sendAfterChannel = false;
    if ($("canal-painel")) { $("canal").scrollIntoView({ block: "center" }); field("canal_quem").focus(); }
    else form.requestSubmit();
  });
  ["htmx:sendError", "htmx:responseError"].forEach((name) => document.body.addEventListener(name, () => (sendAfterChannel = false)));

  // Voltou da tela "Entendi assim" para mudar o texto: o botão tem que funcionar de novo.
  window.addEventListener("pageshow", () => { button.disabled = false; button.textContent = "Analisar o vídeo"; });
  form.addEventListener("submit", (e) => {
    if (!path.value) {
      e.preventDefault(); pick.textContent = "⚠️ Escolha o vídeo primeiro"; pick.scrollIntoView({ block: "center" }); return;
    }
    if (field("canal_quem")?.value.trim()) { e.preventDefault(); sendAfterChannel = true; $("salvar-canal").click(); return; }
    try { localStorage.removeItem("pajau-rascunho"); } catch {}  // daqui em diante ele está no histórico
    button.disabled = true; button.textContent = "Começando…";
  });
}
