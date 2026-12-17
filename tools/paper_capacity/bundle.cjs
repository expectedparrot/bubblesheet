/* Local component test. Mount the two real routes with a synthetic owner. */
const path=require("path");
const project=path.resolve("../frontend"), root=path.join(project,"src/components/Home/routes/HumanSurveys/routes/HumanSurveyId/routes");
const out=process.argv[2],modules=process.env.NODE_PATH;
const setup={
 name:"ownerFixture",
 setup(build){
  build.onResolve({filter:/^\.\.\/\.\.\/(HumanSurveyId|HumanSurveyActionButtons|QRCodeModal)$/}, args=>({path:args.path,namespace:'fixture'}));
  build.onResolve({filter:/^fixture$/},()=>({path:'../../HumanSurveyId',namespace:'fixture'}));
  build.onLoad({filter:/.*/,namespace:'fixture'},args=>({
   contents:"import {createContext} from 'react';export const SurveyContext=createContext(null);export const CopyRespondentLinkBtn=()=>null;export default ()=>null;",resolveDir:project
  }));
 }
};
require("esbuild").build({
 stdin:{loader:'tsx',resolveDir:root,contents:`
  import {createRoot} from 'react-dom/client';
  import {RouterProvider,createBrowserRouter} from 'react-router-dom';
  import {QueryClientProvider, QueryClient} from '@tanstack/react-query';
  import {SurveyContext} from 'fixture';
  import Collect from './Collect/Collect';
  import {useForms} from './Collect/paper';
  import Panel from './Responses/PaperCollection';
  const id=document.body.dataset.id
  function Responses(){
   const data=useForms(id)
   return <Panel active surveyId={id} forms={data.data??[]} refreshForms={data.refetch}/>
  }
  const router=createBrowserRouter([{path:'/collect',element:<Collect/>},{path:'/responses',element:<Responses/>}])
  createRoot(document.querySelector('#root')).render(<QueryClientProvider client={new QueryClient()}><SurveyContext.Provider value={{id,is_owned_by_user:true,is_active:true}}><RouterProvider router={router}/></SurveyContext.Provider></QueryClientProvider>);
 `},nodePaths:[modules],bundle:true,jsx:"automatic",alias:{"@":path.join(project,"src")},plugins:[setup],
 define:{'process.env.NODE_ENV':'"production"'},outfile:path.join(out,'panel.js')
}).catch(()=>process.exitCode=1)
