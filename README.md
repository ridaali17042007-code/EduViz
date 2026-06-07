# EduViz Insight Studio 🌌🏆
> **An Autonomous AI Data Scientist Suite** — Built for the AWS "Ship with Kiro" Hackathon.

EduViz Insight Studio is a premium, high-performance web ecosystem designed to democratize data analytics. It seamlessly transforms raw CSV or Excel datasets into interactive, insight-driven dashboards in under three seconds—pairing robust statistical computing with real-time AI logic.

---

## 🏗️ The Spec-Driven Kiro Workflow
This entire production-grade suite was architected, implemented, and hardened autonomously using **Kiro**, Amazon’s AI-powered development environment, passing **25/25 automated unit tests** with zero manual debugging loops.
* **Requirements & Design:** Guided by Kiro's structured `.kiro/specs/` blueprint mapping out 11 acceptance criteria and 16 strict structural correctness properties.
* **Execution:** 57 modular implementation tasks compiled flawlessly across an isolated dependency graph.

---

## 🚀 Core Modules & Engineering Features

### 📊 1. Core Analytics Dashboard & Contextual AI
* **7-Stage Data Pipeline:** Automated ingestion handling validation, UTF-8 parsing, and structural data profiling on upload.
* **Privacy-Compliant AI (Groq + Llama 3.1):** Instead of exposing raw user records, the engine maps a metadata-only statistical profile to the Groq API key, maintaining 100% data privacy while returning hyper-targeted answers in milliseconds.
* **Outlier Surfacing:** Full pandas engine scans (mean, deviation, min, max) featuring dynamic visual alerts highlighting row maximums.

### 📈 2. Time Series Explorer
* **Dynamic Smoothing:** Hardware-accelerated moving average rendering via custom Plotly configurations.
* **Trend Intelligence:** Real-time directional trend classification calculated locally via Ordinary Least Squares (OLS) linear regression.
* **Mathematical LaTeX Overlay:** On-the-fly variance calculations showing exactly what percentage of short-term noise the current window filters out.

### 🔬 3. Advanced Analytics & Statistical Co-Movement
* **Pearson Correlation Matrix:** Beautifully rendered using a custom Radiant Gold diverging colorscale, auto-surfacing the strongest variable pairings.
* **Feature Importance:** Automatically switches to variance-based information tracking when handling categorical dataset boundaries.

### 🎓 4. Interactive Data Academy
* Bridges the gap between utility and literacy by acting as a living data science textbook, rendering complex statistical notations in pure LaTeX while adapting module suggestions to the user's uploaded dataset structure.

---

## 🛠️ Tech Stack & Architecture
* **Frontend UI Framework:** Streamlit (Custom Midnight Navy, Slate, and Radiant Gold Enterprise Theme)
* **AI Orchestration Engine:** Groq Cloud API (`llama3-8b-8192`)
* **Computation Core:** Pandas, NumPy, Scikit-learn
* **Visualization Pipeline:** Plotly Express (Hardware Accelerated)
* **Testing Suite:** Pytest

---

## ⚙️ Local Installation & Setup

1. **Clone the Repository:**
```bash
   git clone [https://github.com/YOUR_USERNAME/eduviz-insight-studio.git](https://github.com/YOUR_USERNAME/eduviz-insight-studio.git)
   cd eduviz-insight-studio
