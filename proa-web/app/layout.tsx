import "./globals.css";
import "./theme.css";
import "./polish.css";
import NavLinks from "./nav-links";

export const metadata = {
  title: "ProA Predictor",
  description: "Predicciones, clasificación y estadísticas de la Pro A alemana de baloncesto",
};

export const viewport = {
  themeColor: "#0d0d10",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es">
      <body>
        <a href="#contenido" className="skip-link">Saltar al contenido</a>
        <div className="shell">
          <div className="topbar">
            <a href="/" className="brand">
              <span className="ball">🏀</span> PROA <span>PREDICTOR</span>
            </a>
            <NavLinks />
          </div>
          <main id="contenido">{children}</main>
          <footer>
            Datos vía RealGM · modelo XGBoost entrenado con Elo, Four Factors
            y forma reciente.
          </footer>
        </div>
      </body>
    </html>
  );
}
