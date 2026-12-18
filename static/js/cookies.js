const notice = document.querySelector(".cookie-notice");
const dismiss = document.querySelector("#dismiss-cookies");
const reset = document.querySelector("#reset-cookies");
const name = "jewelry_cookie_notice";
const attributes = "; Path=/; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");

const acknowledged = () => document.cookie.split(";").some(cookie => cookie.trim() === name + "=1");
notice.hidden = acknowledged();
reset.hidden = !notice.hidden;

dismiss.addEventListener("click", () => {
    document.cookie = name + "=1; Max-Age=15552000" + attributes;
    notice.hidden = true;
    reset.hidden = !acknowledged();
    document.querySelector("main").focus({ preventScroll: true });
});

reset.addEventListener("click", () => {
    document.cookie = name + "=; Max-Age=0" + attributes;
    notice.hidden = false;
    reset.hidden = true;
    dismiss.focus();
});
