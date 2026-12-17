const $ = (selector) => document.querySelector(selector);
const panel = $("#weatherPanel");
const status = $("#wxStatus");
let current = null,
  pending = false,
  revision = 0;

function show(report) {
  current = report;
  $("#report").hidden = !report;
  $("#forgetPlace").hidden = !report;
  $("#summary").textContent = report
    ? report.label + " · " + report.temp + "°"
    : "Погода";
  if (!report) {
    for (const id of [
      "place",
      "geo",
      "temperature",
      "sky",
      "measurements",
      "stamp",
    ])
      $("#" + id).replaceChildren();
    return;
  }
  $("#place").textContent = report.label;
  $("#geo").textContent = [
    report.region,
    report.lat + "°, " + report.lon + "°",
    report.zone,
  ]
    .filter(Boolean)
    .join(" · ");
  $("#temperature").textContent = report.temp + " °C";
  $("#sky").textContent =
    report.sky + " · ощущается как " + report.feels + " °C";
  const list = $("#measurements");
  list.replaceChildren();
  for (const [name, value] of [
    ["Влажность", report.humidity + " %"],
    ["Ветер", report.wind + " м/с"],
    ["Давление", report.pressure + " гПа"],
    ["Осадки", report.precip + " мм"],
  ]) {
    const label = document.createElement("dt"),
      reading = document.createElement("dd");
    label.textContent = name;
    reading.textContent = value;
    list.append(label, reading);
  }
  $("#stamp").textContent =
    "Open-Meteo · " + report.local_time + " по местному времени";
}

function position() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation)
      return reject(Error("Геолокация недоступна. Укажите город."));
    navigator.geolocation.getCurrentPosition(
      ({ coords }) =>
        resolve({
          lat: +coords.latitude.toFixed(2),
          lon: +coords.longitude.toFixed(2),
        }),
      () =>
        reject(
          Error(
            "Нет доступа к местоположению. Проверьте разрешение или введите город.",
          ),
        ),
      { timeout: 14000, maximumAge: 60000, enableHighAccuracy: false },
    );
  });
}

export function setupWeather(call) {
  const controls = [$("#lookup"), $("#locate"), $("#wxRefresh")];
  async function update(action) {
    if (pending && action !== "clear") return;
    const request = ++revision;
    pending = true;
    controls.forEach((button) => (button.disabled = true));
    status.textContent =
      action === "device"
        ? "Определяю место…"
        : action === "read"
          ? ""
          : "Обновляю…";
    $("#forgetPlace").hidden = action === "read" && !current;
    try {
      const data = { action };
      if (action === "device") Object.assign(data, await position());
      if (action === "city") data.city = $("#city").value.trim();
      if (request !== revision) return;
      const response = await call("/weather", data);
      if (request !== revision) return;
      show(response.report);
      status.textContent = action === "clear" ? "Место и погода сброшены." : "";
      if (action === "city" || action === "clear") $("#city").value = "";
    } catch (error) {
      if (request === revision) status.textContent = error.message;
    } finally {
      if (request === revision) {
        controls.forEach((button) => (button.disabled = false));
        pending = false;
        $("#forgetPlace").hidden = !current;
      }
    }
  }
  $("#weather").onclick = () => panel.showModal();
  $("#wxClose").onclick = () => panel.close();
  $("#locate").onclick = () => update("device");
  $("#wxRefresh").onclick = () => update("refresh");
  $("#forgetPlace").onclick = () => update("clear");
  $("#cityForm").onsubmit = (event) => {
    event.preventDefault();
    update("city");
  };
  update("read");
  setInterval(() => {
    if (current && Date.now() / 1000 - current.updated >= 1800)
      update("refresh");
  }, 60000);
}
