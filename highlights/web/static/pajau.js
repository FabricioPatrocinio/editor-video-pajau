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
  const path = document.getElementById("caminho"), button = document.getElementById("analisar");
  const pick = document.getElementById("escolher"), shown = document.getElementById("escolhido");

  // Mostra o vídeo escolhido; o caminho fica no campo (é ele que vai para a análise).
  const use = (fullPath) => {
    if (!fullPath) return;
    path.value = fullPath;
    shown.textContent = "✅ " + fullPath.split(/[\\/]/).pop();
    shown.classList.remove("d-none");
  };
  pick.addEventListener("click", async () => {
    pick.disabled = true; pick.textContent = "Escolha o vídeo na janela que abriu…";
    const answer = await fetch("/escolher-arquivo", { method: "POST" }).then((r) => r.json()).catch(() => ({}));
    pick.disabled = false; pick.textContent = "📂 Escolher o vídeo no PC";
    if (answer.caminho) use(answer.caminho);
  });
  document.getElementById("recentes").addEventListener("click", (e) => {
    const item = e.target.closest("[data-path]");
    if (item) use(item.dataset.path);
  });

  // Formato: a duração muda de unidade e o bloco do Short aparece.
  const duration = document.getElementById("duracao");
  const applyFormat = (radio, keepValue) => {
    document.getElementById("dur-unit").textContent = radio.dataset.unit;
    document.getElementById("dur-hint").textContent = radio.dataset.hint;
    duration.min = radio.dataset.min; duration.max = radio.dataset.max;
    if (!keepValue) duration.value = radio.dataset.value;
    document.getElementById("short-opts").classList.toggle("d-none", radio.value !== "9:16");
  };
  form.querySelectorAll("input[name=formato]").forEach((r) => r.addEventListener("change", () => applyFormat(r, false)));
  applyFormat(form.querySelector("input[name=formato]:checked") || form.querySelector("input[name=formato]"), false);

  const zoom = form.querySelector("input[name=zoom]"), cam = form.querySelector("input[name=camera]");
  zoom?.addEventListener("input", () => (document.getElementById("zoom-val").textContent = zoom.value));
  cam?.addEventListener("input", () => (document.getElementById("cam-val").textContent = cam.value + "%"));
  form.querySelectorAll("input[name=layout]").forEach((r) => r.addEventListener("change", () => {
    const camera = form.querySelector("input[name=layout]:checked").value === "camera";
    form.querySelectorAll(".cam-box").forEach((el) => el.classList.toggle("d-none", !camera));
    document.getElementById("zoom-box").classList.toggle("d-none", camera);
  }));

  // Voltou da tela "Entendi assim" para mudar o texto: o botão tem que funcionar de novo.
  window.addEventListener("pageshow", () => { button.disabled = false; button.textContent = "Analisar a live"; });
  form.addEventListener("submit", (e) => {
    if (!path.value.trim()) { e.preventDefault(); shown.textContent = "⚠️ Escolha a live primeiro"; shown.classList.remove("d-none"); return; }
    button.disabled = true; button.textContent = "Começando…";
  });
}
