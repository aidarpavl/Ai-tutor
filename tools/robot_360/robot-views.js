(() => {
  const image = document.getElementById("robotImage");
  const imageFolder = new URL("robot-images/", document.currentScript.src);
  const toggle = document.getElementById("v360btn");
  const controls = document.getElementById("v360ui");
  const slider = document.getElementById("v360slider");
  const buttons = Array.from(controls.querySelectorAll("[data-view]"));
  const views = buttons.map(button => button.dataset.view);
  const portraits = {idle: "ready", listen: "listen", think: "think", speak: "speak"};
  let viewing = !toggle;
  let selectedView = 0;
  let state = "idle";
  let celebrationTimer;
  let speechFrame;

  function display() {
    const frame = viewing ? views[selectedView] : portraits[state] || portraits.idle;
    const mouthClosed = frame === "speak" && typeof lips !== "undefined" &&
      lips.active && lips.sample()[0] < 0.27;
    const filename = mouthClosed ? "speak-closed" : frame;
    const source = new URL(filename + ".webp", imageFolder).href;
    if (image.src !== source) image.src = source;
  }

  function animateSpeech() {
    display();
    speechFrame = requestAnimationFrame(animateSpeech);
  }

  function selectView(index) {
    selectedView = index;
    slider.value = index;
    slider.setAttribute("aria-valuetext", buttons[index].textContent);
    buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(i === index)));
    display();
  }

  if (toggle) {
    const syncToggle = () => {
      controls.classList.toggle("hidden", !viewing);
      toggle.classList.toggle("on", viewing);
      toggle.setAttribute("aria-expanded", String(viewing));
    };
    toggle.onclick = () => {
      viewing = !viewing;
      syncToggle();
      selectView(selectedView);
    };
    syncToggle();
    window.robot = {
      get state() { return state; },
      set state(value) {
        if (state === value) return;
        state = value;
        cancelAnimationFrame(speechFrame);
        if (state === "speak") animateSpeech();
        else display();
      },
      celebrate() {
        clearTimeout(celebrationTimer);
        image.classList.remove("robot-celebrate");
        requestAnimationFrame(() => {
          image.classList.add("robot-celebrate");
          celebrationTimer = setTimeout(() => image.classList.remove("robot-celebrate"), 700);
        });
      }
    };
    for (const name of [...Object.values(portraits), "speak-closed"]) {
      const preload = new Image();
      preload.src = new URL(name + ".webp", imageFolder).href;
    }
  }

  slider.oninput = () => selectView(Number(slider.value));
  buttons.forEach((button, index) => button.onclick = () => selectView(index));
  selectView(0);
})();
