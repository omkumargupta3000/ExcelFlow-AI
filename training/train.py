"""Train RandomForestClassifier and export a portable, inspectable JSON tree ensemble."""
from pathlib import Path
import json
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score,f1_score,classification_report,confusion_matrix
from excelflow.engine import Engine
from excelflow.model import features,FEATURE_NAMES
from .dataset import split_examples

def matrix(groups):
    x=[];y=[]
    for wb,labels in groups:
        e=Engine(wb)
        for key,role in labels.items():
            x.append(features(e,key));y.append(role)
    return x,y

def main():
    train,test=split_examples()
    X,y=matrix(train);Xt,yt=matrix(test)
    m=RandomForestClassifier(n_estimators=48,max_depth=10,min_samples_leaf=2,class_weight='balanced',random_state=42,n_jobs=1)
    m.fit(X,y);p=m.predict(Xt)
    meta={'trained':True,'mode':'random forest','algorithm':'scikit-learn RandomForestClassifier','train_workbooks':len(train),
      'holdout_workbooks':len(test),'train_cells':len(y),'holdout_cells':len(yt),'train_families':9,'holdout_families':3,
      'holdout_accuracy':round(accuracy_score(yt,p),4),'holdout_f1_macro':round(f1_score(yt,p,average='macro'),4),
      'split':'Entire synthetic workbook families 9–11 held out; no private Excel files in training data.',
      'caveat':'Synthetic benchmark only; not production workbook accuracy. Role suggestions require review.',
      'features':FEATURE_NAMES,'report':classification_report(yt,p,output_dict=True,zero_division=0),
      'confusion_matrix':confusion_matrix(yt,p,labels=m.classes_).tolist()}
    trees=[]
    for forest_tree in m.estimators_:
        t=forest_tree.tree_
        trees.append({'left':t.children_left.tolist(),'right':t.children_right.tolist(),'feature':t.feature.tolist(),
                      'threshold':[round(float(x),8) for x in t.threshold],
                      'value':[[round(float(x),9) for x in row[0]] for row in t.value]})
    data={'metadata':meta,'classes':m.classes_.tolist(),'trees':trees}
    Path('model').mkdir(exist_ok=True)
    Path('model/cell_roles.json').write_text(json.dumps(data,separators=(',',':')))
    Path('model/metrics.json').write_text(json.dumps(meta,indent=2))
    print(json.dumps({k:meta[k] for k in ['train_workbooks','holdout_workbooks','train_cells','holdout_cells','holdout_accuracy','holdout_f1_macro']},indent=2))
if __name__=='__main__':main()
