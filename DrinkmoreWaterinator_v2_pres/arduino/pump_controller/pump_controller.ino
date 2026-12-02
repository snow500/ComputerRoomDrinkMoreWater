// pump_controller.ino — DrinkMoreWaterinator v1
// Dummer Serial-Worker für Uno R3 + L293D-Motor-Shield (TC-9072484).
// Das Gehirn läuft auf dem Mac (Agent + AGENTS.md) — hier nur Befehle ausführen.
//
// Protokoll (9600 Baud, Zeilen mit \n, Antworten mit \n):
//   PING             -> PONG
//   PUMP <ms> <duty> -> OK PUMP <ms> <duty>   ... nach Ende: DONE <ms>
//                      (zuerst 5 s LED-Vorwarnung, dann erst pumpen)
//   STOP             -> OK STOP               (+ DONE <rest_ms> falls Shot abgebrochen)
//                      (die 5-s-Vorwarnung wird NICHT abgebrochen — Deko, Beschluss Till 02.12.2026)
//   LED ON|OFF       -> OK LED ON|OFF         (rote LED an A0, wie im Beispielcode)
//   sonstiges        -> ERR UNKNOWN | ERR RANGE | ERR BUSY
//
// Sicherheit:
//   - Hard-Cap MAX_PUMP_MS pro Befehl (zweite Schranke neben dem Agent)
//   - Vorwarnung vor JEDEM Shot: LED (A0) blinkt 5 s schnell (250 ms), dann läuft
//     der Motor — gilt für alle Aufrufer (Agent-Shots, YHTDN, manuelle Tests),
//     weil sie in der Firmware sitzt
//   - Motor nur FORWARD (Pumpen-Richtung), nach jedem Shot automatisch AUS
//   - "Druck" (Duty) = Stotterbetrieb in Firmware: Zyklus CYCLE_MS,
//     duty% davon AN — timing-sicher, kein Serial-Jitter
//
// Motorport: M2 (wie im getesteten Beispiel). 12 V externes Netzteil am Shield.

#include <AFMotor.h>

AF_DCMotor motor(2);

const unsigned long MAX_PUMP_MS = 30000;  // Firmware-Hard-Cap
const unsigned long CYCLE_MS   = 1500;    // Stotter-Zyklus (wie Draft)
const uint8_t RUN_SPEED        = 255;     // Volllauf; Duty regelt AN/AUS-Anteil

// LED-Vorwarnung — rote LED an A0 (als Digitalpin, wie im Beispielcode Example1)
const uint8_t LED_PIN          = A0;
const unsigned long WARN_MS    = 5000;    // Blinkdauer vor jedem Shot
const unsigned long WARN_BLINK = 250;     // Blink-Tempo an/aus (ms, Beschluss Till)

bool           running      = false;
bool           warning      = false;   // 5-s-Vorwarnung aktiv (Deko: nicht abbrechbar)
unsigned long  warn_end     = 0;
unsigned long  shot_total   = 0;   // Gesamtdauer des laufenden Shots (ms)
unsigned long  shot_end     = 0;   // millis()-Deadline
unsigned long  duty_pct     = 100; // AN-Anteil in %
unsigned long  cycle_start  = 0;

void pumpOff() {
  motor.run(RELEASE);
  digitalWrite(LED_PIN, LOW);   // LED aus, wenn nichts gepumpt wird
  running = false;
}

void setup() {
  Serial.begin(9600);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  motor.setSpeed(RUN_SPEED);
  motor.run(RELEASE);
  Serial.println("READY");   // Mac wartet darauf nach Öffnen des Ports
}

void loop() {
  if (warning)      tickWarning();
  else if (running) tickPump();
  handleSerial();
}

// ---------------- Serial ----------------

void handleSerial() {
  static char buf[32];
  static uint8_t idx = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      buf[idx] = 0;
      parse(buf);
      idx = 0;
    } else if (c != '\r' && idx < sizeof(buf) - 1) {
      buf[idx++] = c;
    }
  }
}

void parse(char *line) {
  if (strcmp(line, "PING") == 0) { Serial.println("PONG"); return; }

  if (strcmp(line, "STOP") == 0) {
    if (running) {
      unsigned long rest = shot_end > millis() ? shot_end - millis() : 0;
      pumpOff();
      Serial.println("OK STOP");
      Serial.print("DONE "); Serial.println(rest);
    } else {
      Serial.println("OK STOP");
    }
    return;
  }

  if (strncmp(line, "LED ", 4) == 0) {
    if (strcmp(line + 4, "ON") == 0) {
      digitalWrite(LED_PIN, HIGH);
      Serial.println("OK LED ON");
    } else if (strcmp(line + 4, "OFF") == 0) {
      digitalWrite(LED_PIN, LOW);
      Serial.println("OK LED OFF");
    } else {
      Serial.println("ERR RANGE");
    }
    return;
  }

  if (strncmp(line, "PUMP ", 5) == 0) {
    long ms   = strtol(line + 5, NULL, 10);
    char *sp  = strchr(line + 5, ' ');
    long duty = sp ? strtol(sp + 1, NULL, 10) : 100;
    if (ms <= 0 || ms > (long)MAX_PUMP_MS || duty <= 0 || duty > 100) {
      Serial.println("ERR RANGE");
      return;
    }
    if (running || warning) { Serial.println("ERR BUSY"); return; }
    shot_total  = (unsigned long)ms;
    duty_pct    = (unsigned long)duty;
    // Erst 5 s LED-Vorwarnung (Deko), dann erst pumpen:
    // shot_end/cycle_start setzt tickWarning() beim Umschalten auf running.
    warning     = true;
    warn_end    = millis() + WARN_MS;
    Serial.print("OK PUMP "); Serial.print(ms);
    Serial.print(' '); Serial.println(duty);
    return;
  }

  Serial.println("ERR UNKNOWN");
}

// ---------------- LED-Vorwarnung + Stotterbetrieb ----------------

void tickWarning() {
  unsigned long now = millis();
  if (now >= warn_end) {
    // Vorwarnung vorbei — jetzt der eigentliche Shot:
    warning     = false;
    shot_end    = millis() + shot_total;
    cycle_start = millis();
    running     = true;
    digitalWrite(LED_PIN, HIGH);   // LED bleibt an, solange gepumpt wird
    return;
  }
  digitalWrite(LED_PIN, ((now / WARN_BLINK) % 2) ? HIGH : LOW);  // schnell blinken
}

void tickPump() {
  unsigned long now = millis();
  if (now >= shot_end) {
    pumpOff();
    Serial.print("DONE "); Serial.println(shot_total);
    return;
  }
  if (duty_pct >= 100) {          // Volllauf
    motor.run(FORWARD);
    return;
  }
  // Phase innerhalb des Zyklus: duty% AN, Rest AUS
  unsigned long phase = (now - cycle_start) % CYCLE_MS;
  unsigned long on_ms = CYCLE_MS * duty_pct / 100;
  if (phase < on_ms) motor.run(FORWARD);
  else               motor.run(RELEASE);
}
