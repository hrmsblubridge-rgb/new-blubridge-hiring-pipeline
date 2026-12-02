import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider } from "./context/AuthContext";
import { ProtectedRoute } from "./components/ProtectedRoute";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Dashboard from "./pages/Dashboard";
import Summary from "./pages/Summary";
import Applicants from "./pages/Roles";
import RoleDrillDown from "./pages/RoleDrillDown";
import AttendedApplicants from "./pages/AttendedRoles";
import AttendedDrillDown from "./pages/AttendedDrillDown";
import JobsKeywords from "./pages/JobsKeywords";
import ManageJobRoles from "./pages/ManageJobRoles";
import HiringForms from "./pages/HiringForms";
import InterviewReports from "./pages/InterviewReports";
import UpdateScores from "./pages/UpdateScores";
import JobOpenings from "./pages/JobOpenings";
import SetHolidays from "./pages/SetHolidays";
import LockSlot from "./pages/LockSlot";
import VerifyOTP from "./pages/VerifyOTP";
import PublicRegistration from "./pages/PublicRegistration";
import InterviewSchedule from "./pages/InterviewSchedule";
import AiConsentManage from "./pages/AiConsentManage";
import CollegeSchedules from "./pages/CollegeSchedules";
import CollegeRegistration from "./pages/CollegeRegistration";
import CandidateJourney from "./pages/CandidateJourney";
import ScoreRound from "./pages/ScoreRound";
import WhatsAppResend from "./pages/WhatsAppResend";
import Help from "./pages/Help";
import ManualAlerts from "./pages/ManualAlerts";
import ManualOtpVerify from "./pages/ManualOtpVerify";
import EditApplicantInfo from "./pages/EditApplicantInfo";
import OtpCorrectionRequests from "./pages/OtpCorrectionRequests";
import MissingApplicants from "./pages/MissingApplicants";
import TesterCredentials from "./pages/TesterCredentials";
import AICallingDashboard from "./pages/ai-calling/AICallingDashboard";
import AITestingMode from "./pages/ai-calling/TestingMode";
import AILiveMode from "./pages/ai-calling/LiveMode";
import AIPendingAuthorization from "./pages/ai-calling/PendingAuthorization";
import AICallHistory from "./pages/ai-calling/CallHistory";
import AICallingSettings from "./pages/ai-calling/AICallingSettings";
import InterviewAvailabilitySettings from "./pages/ai-calling/InterviewAvailabilitySettings";
import TeamScore from "./pages/TeamScore";
import Profile from "./pages/Profile";
import PublicJobView from "./pages/PublicJobView";
import AssessmentsHub from "./pages/assessments/AssessmentsHub";
import CampaignDetail from "./pages/assessments/CampaignDetail";
import CandidateTest from "./pages/assessments/CandidateTest";
import { Toaster } from "./components/ui/sonner";

function App() {
    return (
        <div className="App">
            <AuthProvider>
                <BrowserRouter>
                    <Routes>
                        <Route path="/login" element={<Login />} />
                        <Route path="/home" element={<ProtectedRoute><Home /></ProtectedRoute>} />
                        <Route path="/dashboard" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />
                        <Route path="/summary" element={<ProtectedRoute><Summary /></ProtectedRoute>} />
                        <Route path="/roles" element={<ProtectedRoute><Applicants /></ProtectedRoute>} />
                        <Route path="/roles/:jobRole" element={<ProtectedRoute><RoleDrillDown /></ProtectedRoute>} />
                        <Route path="/attended-roles" element={<ProtectedRoute><AttendedApplicants /></ProtectedRoute>} />
                        <Route path="/attended-roles/:jobRole" element={<ProtectedRoute><AttendedDrillDown /></ProtectedRoute>} />
                        <Route path="/jobs-keywords" element={<ProtectedRoute><JobsKeywords /></ProtectedRoute>} />
                        <Route path="/manage-job-roles" element={<ProtectedRoute><ManageJobRoles /></ProtectedRoute>} />
                        <Route path="/hiring-forms" element={<ProtectedRoute><HiringForms /></ProtectedRoute>} />
                        <Route path="/interview-reports" element={<ProtectedRoute><InterviewReports /></ProtectedRoute>} />
                        <Route path="/update-scores" element={<ProtectedRoute><UpdateScores /></ProtectedRoute>} />
                        <Route path="/job-openings" element={<ProtectedRoute><JobOpenings /></ProtectedRoute>} />
                        <Route path="/set-holidays" element={<ProtectedRoute><SetHolidays /></ProtectedRoute>} />
                        <Route path="/lock-slot" element={<ProtectedRoute><LockSlot /></ProtectedRoute>} />
                        <Route path="/verify-otp" element={<ProtectedRoute><VerifyOTP /></ProtectedRoute>} />
                        <Route path="/college-schedules" element={<ProtectedRoute><CollegeSchedules /></ProtectedRoute>} />
                        <Route path="/candidate-journey" element={<ProtectedRoute><CandidateJourney /></ProtectedRoute>} />
                        <Route path="/score-round" element={<ProtectedRoute><ScoreRound /></ProtectedRoute>} />
                        <Route path="/whatsapp-resend" element={<ProtectedRoute><WhatsAppResend /></ProtectedRoute>} />
                        <Route path="/help" element={<ProtectedRoute><Help /></ProtectedRoute>} />
                        <Route path="/manual-alerts" element={<ProtectedRoute><ManualAlerts /></ProtectedRoute>} />
                        <Route path="/manual-otp-verify" element={<ProtectedRoute><ManualOtpVerify /></ProtectedRoute>} />
                        <Route path="/edit-applicant" element={<ProtectedRoute><EditApplicantInfo /></ProtectedRoute>} />
                        <Route path="/assessments" element={<ProtectedRoute><AssessmentsHub /></ProtectedRoute>} />
                        <Route path="/assessments/:campaignId" element={<ProtectedRoute><CampaignDetail /></ProtectedRoute>} />
                        <Route path="/otp-correction-requests" element={<ProtectedRoute><OtpCorrectionRequests /></ProtectedRoute>} />
                        <Route path="/missing-applicants" element={<ProtectedRoute><MissingApplicants /></ProtectedRoute>} />
                        <Route path="/team-score" element={<ProtectedRoute><TeamScore /></ProtectedRoute>} />
                        <Route path="/tester-credentials" element={<ProtectedRoute><TesterCredentials /></ProtectedRoute>} />
                        <Route path="/ai-calling" element={<ProtectedRoute><AICallingDashboard /></ProtectedRoute>} />
                        <Route path="/ai-calling/testing" element={<ProtectedRoute><AITestingMode /></ProtectedRoute>} />
                        <Route path="/ai-calling/live" element={<ProtectedRoute><AILiveMode /></ProtectedRoute>} />
                        <Route path="/ai-calling/pending-authorization" element={<ProtectedRoute><AIPendingAuthorization /></ProtectedRoute>} />
                        <Route path="/ai-calling/history" element={<ProtectedRoute><AICallHistory /></ProtectedRoute>} />
                        <Route path="/ai-calling/settings" element={<ProtectedRoute><AICallingSettings /></ProtectedRoute>} />
                        <Route path="/settings/interview-availability" element={<ProtectedRoute><InterviewAvailabilitySettings /></ProtectedRoute>} />
                        <Route path="/profile" element={<ProtectedRoute><Profile /></ProtectedRoute>} />
                        <Route path="/register/college" element={<CollegeRegistration />} />
                        <Route path="/register/:formId" element={<PublicRegistration />} />
                        <Route path="/schedule-interview/:token" element={<InterviewSchedule />} />
                        <Route path="/ai-consent" element={<AiConsentManage />} />
                        <Route path="/ai-consent/*" element={<AiConsentManage />} />
                        <Route path="/jobs/view/:openingId" element={<PublicJobView />} />
                        <Route path="/assessment/:campaignId" element={<CandidateTest />} />
                        <Route path="/" element={<Navigate to="/home" replace />} />
                        <Route path="*" element={<Navigate to="/home" replace />} />
                    </Routes>
                </BrowserRouter>
                <Toaster />
            </AuthProvider>
        </div>
    );
}

export default App;
