import { initializeApp } from "https://www.gstatic.com/firebasejs/12.14.0/firebase-app.js";
import {
    getMessaging,
    getToken,
    isSupported,
    onMessage
} from "https://www.gstatic.com/firebasejs/12.14.0/firebase-messaging.js";

const firebaseConfig = {
    apiKey: "AIzaSyD7ppWfktzATB9VOSyRBA8_Owg6g5icLaQ",
    authDomain: "ayojon-7e930.firebaseapp.com",
    projectId: "ayojon-7e930",
    storageBucket: "ayojon-7e930.firebasestorage.app",
    messagingSenderId: "796921446807",
    appId: "1:796921446807:web:a473ec10e1822d7a9fc4d2",
    measurementId: "G-F8T8V7WS1H"
};

const vapidKey =
    "BCbTUwYDydWgv1zPSn6nFnYyFmDNd4717WfRb7cPRdoz2Wq4FamQL5P41WOLNHUCyYvlMT584pkrFlUgkHWd5Y8";

// A small box on the page. It shows the message also when Windows or the browser hides pop-ups.
function showOnPage(title, body, link) {
    let area = document.getElementById("push-toasts");
    if (!area) {
        area = document.createElement("div");
        area.id = "push-toasts";
        area.className = "toast-container position-fixed bottom-0 end-0 p-3";
        area.setAttribute("aria-live", "polite");
        document.body.appendChild(area);
    }

    const box = document.createElement("div");
    box.className = "toast show";
    box.setAttribute("role", "status");
    box.style.setProperty("--bs-toast-bg", "#fffdf8");
    box.style.setProperty("--bs-toast-header-bg", "#f4e8d6");

    const head = document.createElement("div");
    head.className = "toast-header";
    const name = document.createElement("strong");
    name.className = "me-auto";
    name.textContent = title;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "btn-close";
    close.setAttribute("aria-label", "Close");
    close.addEventListener("click", () => box.remove());
    head.append(name, close);

    const text = document.createElement("div");
    text.className = "toast-body";
    text.textContent = body + " ";
    // Only links to pages on this site.
    if (link.startsWith("/") && !link.startsWith("//")) {
        const open = document.createElement("a");
        open.href = link;
        open.textContent = "Open";
        text.append(open);
    }

    box.append(head, text);
    area.append(box);
    window.setTimeout(() => box.remove(), 12000);
}

async function startPushNotifications() {
    // The button is only on the Notifications page. Every other page still listens for messages,
    // because Firebase hands them to the open page and shows nothing by itself.
    const button =
        document.getElementById("enable-push-notifications") ||
        document.createElement("button");
    const onNotificationsPage = button.isConnected;

    if (
        !onNotificationsPage &&
        !("Notification" in window && Notification.permission === "granted")
    ) {
        return;
    }

    try {
        if (
            !("Notification" in window) ||
            !("serviceWorker" in navigator) ||
            !(await isSupported())
        ) {
            button.disabled = true;
            button.textContent = "Notifications unsupported";
            return;
        }

        const app = initializeApp(firebaseConfig);
        const messaging = getMessaging(app);

        onMessage(messaging, (payload) => {
            const title =
                payload.notification?.title ||
                payload.data?.title ||
                "Ayojon";

            const body =
                payload.notification?.body ||
                payload.data?.message ||
                "";

            const link = payload.data?.link || "/";

            showOnPage(title, body, link);

            if (Notification.permission === "granted") {
                const notification = new Notification(title, { body });

                notification.onclick = () => {
                    window.focus();
                    window.location.href = link;
                };
            }
        });

        button.addEventListener("click", async () => {
            button.disabled = true;
            button.textContent = "Enabling...";

            try {
                const permission = await Notification.requestPermission();

                if (permission !== "granted") {
                    button.textContent = "Permission not granted";
                    button.disabled = false;
                    return;
                }

                const serviceWorkerRegistration =
                    await navigator.serviceWorker.register(
                        "/firebase-messaging-sw.js"
                    );

                const token = await getToken(messaging, {
                    vapidKey,
                    serviceWorkerRegistration
                });

                if (!token) {
                    throw new Error("Firebase did not return an FCM token.");
                }

                const response = await fetch(button.dataset.registerUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": button.dataset.csrfToken
                    },
                    body: JSON.stringify({ token })
                });

                if (!response.ok) {
                    const result = await response.json().catch(() => ({}));
                    throw new Error(
                        result.error || "Device registration failed: " + response.status
                    );
                }

                button.textContent = "Notifications enabled";
                button.disabled = false;

                console.log("Ayojon FCM device registered successfully.");
            } catch (error) {
                console.error("Ayojon Firebase setup:", error);
                button.textContent = "Retry notifications";
                button.disabled = false;
            }
        });

        button.textContent =
            Notification.permission === "granted"
                ? "Enable notifications"
                : "Enable notifications";

    } catch (error) {
        console.error("Ayojon Firebase initialization:", error);
        button.textContent = "Notifications unavailable";
        button.disabled = true;
    }
}

startPushNotifications();
