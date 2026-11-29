import { Masthead } from "@/components/Masthead";
import { PythonView } from "@/components/PythonView";

export const metadata = { title: "Python · Schemalab" };

export default function PythonPage() {
  return (
    <>
      <Masthead signedIn current="python" />
      <PythonView />
    </>
  );
}
