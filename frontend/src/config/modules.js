// iter177 — Single source of truth for admin modules.
// Consumed by `AppShell.js` (sidebar) and `Home.js` (Modules dashboard).
// Adding, renaming, or reordering a module here updates BOTH places.
//
// Legend
//   label  — Display name
//   desc   — Short description shown on Home tiles only
//   icon   — @phosphor-icons/react component
//   path   — Router path (must match App.js <Route path>)
//   tone   — Home tile color key (see TONE map in Home.js)
//   inShortcuts — when false, the module shows in sidebar only
//                 (reserved for utility pages like OTP Correction Requests)
import {
    ChartBar, FileText, CalendarCheck, PencilLine, Table, MagnifyingGlass,
    Briefcase, FolderOpen, GraduationCap, CalendarBlank, ShieldCheck,
    WhatsappLogo, EnvelopeSimple, Flask, UserMinus, Users, PhoneCall, MapPin,
    UserCircleGear, Exam,
} from '@phosphor-icons/react';

export const MODULES = [
    { label: 'Analytics Dashboard', desc: 'Upload datasets, view summaries and applicants', icon: ChartBar, path: '/dashboard', tone: 'blue' },
    { label: 'Hiring Forms', desc: 'Create form types and application forms with conditions', icon: FileText, path: '/hiring-forms', tone: 'violet' },
    { label: 'Interview Schedule Reports', desc: 'View and export interview schedule data', icon: CalendarCheck, path: '/interview-reports', tone: 'cyan' },
    { label: 'Update Applicants Scores', desc: 'Manage rounds and update candidate scores', icon: PencilLine, path: '/update-scores', tone: 'emerald' },
    { label: 'Score & Round', desc: 'Excel-like table — per-round scores, status, induction dates', icon: Table, path: '/score-round', tone: 'sky' },
    { label: 'Candidate Journey', desc: 'View full lifecycle — rounds, scores, status, induction date', icon: MagnifyingGlass, path: '/candidate-journey', tone: 'indigo' },
    { label: 'Bulk Communication', desc: 'Send Interview Schedule, Schedule Details, OTP, Follow-up or Rejection (Mail + WhatsApp)', icon: WhatsappLogo, path: '/whatsapp-resend', tone: 'whatsapp' },
    { label: 'Manual Applicant Alerts', desc: 'Manually trigger any messaging flow (shortlist / OTP / follow-up / reject) per candidate', icon: EnvelopeSimple, path: '/manual-alerts', tone: 'violet' },
    { label: 'Manual OTP Verify', desc: 'Mark a candidate as Attended (otp_verified=true) by email + phone', icon: ShieldCheck, path: '/manual-otp-verify', tone: 'orange' },
    // iter177 — New Edit Applicant Information module.
    { label: 'Edit Applicant Information', desc: 'Search any applicant by phone or email and edit their profile, status or schedule', icon: UserCircleGear, path: '/edit-applicant', tone: 'navy' },
    // iter178 — Online Test & Assessment module (dev-only feature flag).
    { label: 'Online Assessments', desc: 'Create test campaigns, rounds, question banks and review candidate results', icon: Exam, path: '/assessments', tone: 'indigo' },
    { label: 'Missing Applicants', desc: 'Shortlisted-but-not-scheduled · Scheduled-but-not-attended — filter and export', icon: UserMinus, path: '/missing-applicants', tone: 'rose' },
    { label: 'Tester Credentials', desc: 'Manage QA email/phone pairs that bypass the 6-month registration cooldown', icon: Flask, path: '/tester-credentials', tone: 'pink' },
    { label: 'Create Job Roles', desc: 'Define and manage job titles', icon: Briefcase, path: '/manage-job-roles', tone: 'navy' },
    { label: 'Create Job Openings', desc: 'Publish job openings for recruitment', icon: FolderOpen, path: '/job-openings', tone: 'rose' },
    { label: 'College Drives', desc: 'Configure interview schedules per college and role', icon: GraduationCap, path: '/college-schedules', tone: 'pink' },
    { label: 'Set Holidays', desc: 'Configure holidays to block interview scheduling', icon: CalendarBlank, path: '/set-holidays', tone: 'orange' },
    { label: 'Lock Slot', desc: 'Lock specific dates so no new interviews can be booked', icon: CalendarBlank, path: '/lock-slot', tone: 'rose' },
    { label: 'Team Score', desc: 'Track internal team member scores per round — isolated from hiring pipeline', icon: Users, path: '/team-score', tone: 'indigo' },
    { label: 'Verify Applicant OTP', desc: 'Verify applicant attendance via phone and OTP', icon: ShieldCheck, path: '/verify-otp', tone: 'teal' },
    { label: 'AI Calling', desc: 'AI voice calling for booking, interview and missed interview follow-up', icon: PhoneCall, path: '/ai-calling', tone: 'indigo', sidebarOnly: true },
    { label: 'Chennai Availability', desc: 'Admin controls for Chennai in-person availability prompts', icon: MapPin, path: '/settings/interview-availability', tone: 'teal', sidebarOnly: true },
];

// iter177 — Sidebar always starts with the Modules entry at the top.
// Extra sidebar-only items (not a module) are listed here.
export const SIDEBAR_HEADER = { label: 'Modules', iconKey: 'SquaresFour', path: '/home' };
