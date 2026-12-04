// Built-in decorative effect; no external JavaScript or assets required.
function fireConfetti(booms, durationInSeconds) {
    if (typeof Element.prototype.animate !== "function" ||
        window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const count = Math.max(1, Math.min(50, Math.floor(Number(booms) || 1)));
    const duration = Math.max(0, Math.min(10000, (Number(durationInSeconds) || 0) * 1000));
    const colours = ["#ffd65c", "#41d6c3", "#ee647b", "#79aaff"];
    const burst = () => {
        const x = 60 + Math.random() * 35;
        const y = 8 + Math.random() * 40;
        for (let i = 0; i < 12; i++) {
            if (document.querySelectorAll(".turbo-confetti").length >= 144) break;
            const particle = document.createElement("span");
            particle.className = "turbo-confetti";
            particle.setAttribute("aria-hidden", "true");
            Object.assign(particle.style, {position: "fixed", left: `${x}vw`, top: `${y}vh`,
                width: "7px", height: "9px", background: colours[i % colours.length],
                pointerEvents: "none", zIndex: "9999"});
            document.body.appendChild(particle);
            const dx = Math.round((Math.random() - .5) * 260);
            const dy = 100 + Math.round(Math.random() * 180);
            try {
                particle.animate([{transform: "translate(0,0)", opacity: 1},
                    {transform: `translate(${dx}px,${dy}px) rotate(540deg)`, opacity: 0}],
                    {duration: 1200, easing: "ease-out", fill: "forwards"});
            } finally {
                window.setTimeout(() => particle.remove(), 1300);
            }
        }
    };
    for (let i = 0; i < count; i++) window.setTimeout(burst, duration * i / count);
}

function fireWaterBubbleBurst() {
    const spawnBubbles = (n) => {
        const viewpointWidth = window.innerWidth;

        let elements = [];
        for (let index = 0; index < n; index++) {
            const element = document.createElement("div");
            element.className = "water-bubble";

            const width = Math.round(Math.random() * 7 + 3);
            const diameter = width * 7 + 2;
            element.style.fontSize = `${width}px`;
            element.style.left = Math.round(Math.random() * viewpointWidth - diameter / 2) + "px";
            element.style.bottom = `-${diameter + Math.round(Math.random() * 500)}px`;
            element.style.animationDuration = `${Math.round(Math.random() * 1000 + 500)}ms`;

            document.body.appendChild(element);
            elements.push(element);
        }

        window.setTimeout(() => elements.forEach(element => document.body.removeChild(element)), 2500);
    }

    window.setTimeout(() => spawnBubbles(35), 100);
    window.setTimeout(() => spawnBubbles(45), 250);
    window.setTimeout(() => spawnBubbles(55), 500);
}

export {fireConfetti, fireWaterBubbleBurst};
