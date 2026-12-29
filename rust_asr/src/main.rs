use sherpa_onnx::{OfflineRecognizer, OfflineRecognizerConfig};
use serde::Serialize;
use std::io::{self, Read, Write, BufReader, BufWriter};
use std::path::{Path, PathBuf};

const SAMPLE_RATE: usize = 16000;
const PROTOCOL: u32 = 1;

#[derive(Serialize)]
struct Reply<'a> {
    ok: bool,
    kind: &'a str,
    id: u32,
    protocol: u32,
    text: String,
    tokens: Vec<String>,
    timestamps: Vec<f32>,
    durations: Vec<f32>,
    error: String,
}

fn emit<W: Write>(w: &mut W, value: &Reply<'_>) -> io::Result<()> {
    serde_json::to_writer(&mut *w, value)?;
    w.write_all(b"\n")?;
    w.flush()
}
fn blank(kind: &str, id: u32) -> Reply<'_> {
    Reply{ok:true,kind,id,protocol:PROTOCOL,text:String::new(),tokens:vec![],timestamps:vec![],durations:vec![],error:String::new()}
}
fn path_string(dir:&Path, file:&str) -> Result<String,String> {
    let path=dir.join(file);
    if !path.is_file() {return Err(format!("Missing model file: {}", file))}
    path.into_os_string().into_string().map_err(|_|format!("Invalid model path: {}",file))
}
fn run() -> Result<(),String> {
    let args:Vec<_>=std::env::args_os().skip(1).collect();
    if args.len()==1 && args[0]=="--probe"{
        println!("{{\"ok\":true,\"protocol\":{},\"backend\":\"rust-sherpa-onnx-1.13.8\"}}",PROTOCOL);
        return Ok(());
    }
    if args.len()!=3{return Err("usage: rust-asr.exe model-dir v3|v4 threads".into())}
    let dir=PathBuf::from(&args[0]);
    let v4=match args[1].to_str(){Some("v3")=>false,Some("v4")=>true,_=>return Err("unknown model version".into())};
    let threads=args[2].to_str().and_then(|v|v.parse::<i32>().ok()).filter(|n|(1..=64).contains(n)).ok_or("invalid thread count")?;
    let mut c=OfflineRecognizerConfig::default();
    c.model_config.transducer.encoder=Some(path_string(&dir,"encoder.int8.onnx")?);
    c.model_config.transducer.decoder=Some(path_string(&dir,"decoder.onnx")?);
    c.model_config.transducer.joiner=Some(path_string(&dir,"joiner.onnx")?);
    c.model_config.tokens=Some(path_string(&dir,"tokens.txt")?);
    c.model_config.num_threads=threads;
    c.model_config.provider=Some("cpu".into());
    c.model_config.model_type=Some("nemo_transducer".into());
    c.decoding_method=Some("greedy_search".into());
    c.feat_config.sample_rate=SAMPLE_RATE as i32;
    c.feat_config.feature_dim=if v4 {64} else {80};
    let recognizer=OfflineRecognizer::create(&c).ok_or("cannot create offline recognizer")?;
    let max_n=SAMPLE_RATE*(if v4 {30} else {180});
    let stdin=io::stdin();let stdout=io::stdout();
    let mut r=BufReader::new(stdin.lock());let mut w=BufWriter::new(stdout.lock());
    emit(&mut w,&blank("ready",0)).map_err(|e|e.to_string())?;
    loop {
        // Frame header: u32 LE request id; u32 LE float32 sample count. id=0 closes.
        let mut h=[0u8;8];
        match r.read_exact(&mut h) {
            Ok(())=>(),
            Err(e) if e.kind()==io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(e)=>return Err(e.to_string()),
        }
        let id=u32::from_le_bytes(h[..4].try_into().unwrap());
        let n=u32::from_le_bytes(h[4..].try_into().unwrap()) as usize;
        if id==0 && n==0 { return Ok(()) }
        if n>max_n || id==0 {return Err("invalid request frame".into())}
        let mut data=vec![0u8;4*n];
        r.read_exact(&mut data).map_err(|e|e.to_string())?;
        let audio:Vec<f32>=data.chunks_exact(4).map(|p|f32::from_le_bytes(p.try_into().unwrap())).collect();
        let mut reply=blank("decode",id);
        if audio.iter().any(|v|!v.is_finite()){
            reply.ok=false;reply.error="nonfinite audio".into();
        } else if n>=SAMPLE_RATE*3/10 {
            let stream=recognizer.create_stream();
            stream.accept_waveform(SAMPLE_RATE as i32,&audio);
            recognizer.decode(&stream);
            match stream.get_result(){
                Some(z)=>{ reply.text=z.text; reply.tokens=z.tokens;reply.timestamps=z.timestamps.unwrap_or_default();reply.durations=z.durations.unwrap_or_default();
                    if reply.timestamps.iter().chain(reply.durations.iter()).any(|x|!x.is_finite()){
                        reply.ok=false;reply.error="nonfinite timestamps".into();reply.timestamps.clear();reply.durations.clear();
                    }
                }
                None=>{reply.ok=false;reply.error="recognizer returned no result".into();}
            }
        }
        emit(&mut w,&reply).map_err(|e|e.to_string())?;
    }
}

fn main() {
    if let Err(e)=run(){eprintln!("ASR worker stopped: {e}");std::process::exit(2)}
}
