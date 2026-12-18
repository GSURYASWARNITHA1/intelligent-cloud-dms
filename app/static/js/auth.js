/* Login and Registration form handlers */

document.addEventListener("DOMContentLoaded", () => {
  const alertBox = document.getElementById("auth-alert");
  const loginForm = document.getElementById("login-form");
  const registerForm = document.getElementById("register-form");

  function showAlert(message, type = "error") {
    if (!alertBox) return;
    alertBox.textContent = message;
    alertBox.className = `alert alert-${type}`;
    alertBox.classList.remove("hidden");
  }

  if (loginForm) {
    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("login-submit-btn");
      const email = document.getElementById("login-email").value.trim();
      const password = document.getElementById("login-password").value;

      btn.disabled = true;
      btn.textContent = "Signing In...";
      try {
        await ApiClient.post("/api/auth/login", { email, password });
        window.location.href = "/";
      } catch (err) {
        showAlert(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Sign In to Cloud Vault";
      }
    });
  }

  if (registerForm) {
    registerForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("register-submit-btn");
      const full_name = document.getElementById("register-name").value.trim();
      const email = document.getElementById("register-email").value.trim();
      const password = document.getElementById("register-password").value;
      const confirm = document.getElementById("register-confirm").value;

      if (password !== confirm) {
        showAlert("Passwords do not match.", "error");
        return;
      }

      btn.disabled = true;
      btn.textContent = "Creating Account...";
      try {
        const res = await ApiClient.post("/api/auth/register", {
          full_name,
          email,
          password,
        });
        if (res.authenticated) {
          window.location.href = "/";
        } else {
          showAlert(res.message, "success");
          btn.disabled = false;
          btn.textContent = "Create Cloud Account";
        }
      } catch (err) {
        showAlert(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Create Cloud Account";
      }
    });
  }
});
