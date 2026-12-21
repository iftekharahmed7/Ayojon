import { initializeApp } from "https://www.gstatic.com/firebasejs/12.14.0/firebase-app.js";
import {
    getMessaging,
    isSupported,
    onRegistered,
    onMessage,
    register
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

async function startPushNotifications() {
    const button = document.getElementById("enable-push-notifications");

    if (!button) return;

    try {
        if (!("Notification" in window) ||
            !("serviceWorker" in navigator) ||
            !(await isSupported())) {
            button.disabled = true;
            button.textContent = "Notifications unsupported";
            return;
        }

        const app = initializeApp(firebaseConfig);
        const messaging = getMessaging(app);

        onRegistered(messaging, async (fid) => {
            try {
                const response = await fetch(button.dataset.registerUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": button.dataset.csrfToken
                    },
                    body: JSON.stringify({ fid })
                });

                if (!response.ok) {
                    throw new Error("Device registration failed: " + response.status);
                }

                button.textContent = "Notifications enabled";
                button.disabled = false;
            } catch (error) {
                console.error("Ayojon device registration:", error);
                button.textContent = "Retry notifications";
                button.disabled = false;
            }
        });

        onMessage(messaging, (payload) => {
            const title = payload.notification?.title || payload.data?.title || "Ayojon";
            const body = payload.notification?.body || payload.data?.message || "";
            const link = payload.data?.link || "/";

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

                await register(messaging, {
                    vapidKey,
                    serviceWorkerRegistration
                });

                button.textContent = "Setting up...";
            } catch (error) {
                console.error("Ayojon Firebase setup:", error);
                button.textContent = "Retry notifications";
                button.disabled = false;
            }
        });

        if (Notification.permission === "granted") {
            button.textContent = "Enable notifications";
        }
    } catch (error) {
        console.error("Ayojon Firebase initialization:", error);
        button.textContent = "Notifications unavailable";
        button.disabled = true;
    }
}

startPushNotifications();
